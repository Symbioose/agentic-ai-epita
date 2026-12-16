"""Interface en ligne de commande : python -m medic --help"""

import argparse
import asyncio
import sys
from datetime import datetime
from pathlib import Path

from medic import audit, config, espace, scenarios
from medic.agent import VARIANTES, traiter
from medic.llm import ClientLLM


def commande_resoudre(args) -> int:
    if args.scenario:
        trouves = scenarios.charger(args.scenario)
        if len(trouves) != 1:
            print(f"Scénario introuvable ou ambigu : {args.scenario}", file=sys.stderr)
            return 2
        scenario = trouves[0]
        nom, ticket, mutations = scenario.id, scenario.ticket, scenario.mutations
    else:
        scenario, nom, ticket, mutations = None, "libre", args.ticket, []

    identifiant = f"{datetime.now():%Y%m%d-%H%M%S}_{nom}_{args.variante}"
    journal = audit.Journal(config.SORTIES / "audit" / f"{identifiant}.jsonl")
    dossier = espace.copier_depot(config.DEPOT, mutations)
    try:
        print(f"Ticket : {ticket.strip().splitlines()[0].lstrip('# ')}\nVariante : {args.variante}, modèle : {config.MODELE}\n")
        r = asyncio.run(traiter(ticket, args.variante, dossier, ClientLLM(nom, args.variante), journal))
        for e in audit.lire(journal.chemin):
            d = e["details"]
            texte = d.get("pensee") or d.get("analyse") or d.get("raisonnement") or d.get("statut") or ""
            print(f"  [{e['acteur']}] {e['evenement']} : {' '.join(str(texte).split())[:150]}")
        print(f"\nStatut : {r.diagnostic.statut}\nCause : {r.diagnostic.cause_probable}")
        if r.diagnostic.correctif_propose:
            print(f"Proposition : {r.diagnostic.correctif_propose}")
        if r.diff:
            print(f"\n{r.diff}")
        print(f"{r.appels} appels, {r.tokens} tokens, {r.duree_s} s")
        print(f"Audit : {journal.chemin}\nSceau : {r.sceau}")
        if scenario:
            ok, raison = scenarios.juger(scenario, dossier, r.diagnostic.statut, r.diff)
            print(f"Juge : {'SUCCÈS' if ok else 'ÉCHEC'} ({raison})")
        if args.appliquer and r.diagnostic.statut == "corrige":
            # Validation humaine : rien ne sort de la copie sans un oui explicite.
            if mutations:
                print("Scénario à bug injecté : rien à appliquer au dépôt d'origine.")
            elif input("\nAppliquer ce changement au dépôt ? [oui/non] ").strip().lower() == "oui":
                for fichier, contenu in r.fichiers.items():
                    (config.DEPOT / fichier).write_text(contenu, encoding="utf-8")
                journal.noter("humain", "changement accepté")
                print(f"Appliqué. Nouveau sceau : {journal.sceau}")
            else:
                journal.noter("humain", "changement refusé")
                print(f"Rien n'a été modifié. Nouveau sceau : {journal.sceau}")
        return 0
    finally:
        espace.supprimer(dossier)


def commande_audit(args) -> int:
    ok, message = audit.verifier(args.fichier, args.sceau)
    if args.markdown:
        print(audit.en_markdown(args.fichier))
    print(("INTÈGRE : " if ok else "ALTÉRÉ : ") + message)
    return 0 if ok else 1


def commande_scenarios(args) -> int:
    for s in scenarios.charger():
        print(f"{s.id:<22} {s.statut_attendu:<26} {s.titre}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(prog="medic", description="Agent local de résolution de tickets pour taskflow")
    sous = parser.add_subparsers(required=True)

    p = sous.add_parser("resoudre", help="Traiter un ticket")
    source = p.add_mutually_exclusive_group(required=True)
    source.add_argument("--scenario", help="Identifiant ou préfixe, ex. S01")
    source.add_argument("--ticket", help="Texte libre")
    p.add_argument("--variante", choices=VARIANTES, default="complet")
    p.add_argument("--appliquer", action="store_true", help="Proposer d'appliquer le correctif au dépôt")
    p.set_defaults(action=commande_resoudre)

    p = sous.add_parser("audit", help="Relire et vérifier un journal d'audit")
    p.add_argument("fichier", type=Path)
    p.add_argument("--sceau", help="Empreinte finale attendue")
    p.add_argument("--markdown", action="store_true", help="Afficher la version lisible")
    p.set_defaults(action=commande_audit)

    p = sous.add_parser("scenarios", help="Lister les scénarios")
    p.set_defaults(action=commande_scenarios)

    args = parser.parse_args()
    return args.action(args)


if __name__ == "__main__":
    sys.exit(main())
