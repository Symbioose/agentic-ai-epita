"""Banc d'évaluation : scénarios x variantes x répétitions.

    python -m evaluation.lancer --repetitions 3

Peut être interrompu et relancé : les exécutions déjà enregistrées sont sautées.
"""

import argparse
import asyncio
import csv
import time
from pathlib import Path

from medic import audit, config, espace, scenarios
from medic.agent import VARIANTES, traiter
from medic.llm import ClientLLM

CHAMPS = ["scenario_id", "variante", "repetition", "modele", "succes", "raison", "statut", "statut_attendu",
          "panne", "etapes", "revisions", "verdict", "appels", "appels_echoues", "tokens", "duree_s",
          "categorie_plan", "temoin_retenu", "lignes_modifiees", "sceau"]


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--repetitions", type=int, default=3)
    p.add_argument("--variantes", nargs="+", choices=VARIANTES, default=list(VARIANTES))
    p.add_argument("--scenarios", nargs="+", default=[""], help="Préfixes, ex. S01 S02")
    p.add_argument("--sortie", type=Path, default=config.RACINE / "resultats")
    args = p.parse_args()

    args.sortie.mkdir(parents=True, exist_ok=True)
    fichier = args.sortie / "executions.csv"
    faits = set()
    if fichier.exists():
        with fichier.open(encoding="utf-8") as f:
            faits = {(l["scenario_id"], l["variante"], int(l["repetition"])) for l in csv.DictReader(f)}
    else:
        with fichier.open("w", newline="", encoding="utf-8") as f:
            csv.DictWriter(f, CHAMPS).writeheader()

    choisis = [s for s in scenarios.charger() if any(s.id.startswith(x) for x in args.scenarios)]
    # Répétition en boucle externe : une dérive de la machine touche toutes les variantes.
    travaux = [(s, v, r) for r in range(args.repetitions) for s in choisis for v in args.variantes
               if (s.id, v, r) not in faits]
    debut = time.time()
    for i, (s, variante, rep) in enumerate(travaux, 1):
        journal = audit.Journal(args.sortie / "audit" / f"{s.id}_{variante}_{rep}.jsonl")
        llm = ClientLLM(s.id, variante, rep, args.sortie / "costs.csv")
        dossier = espace.copier_depot(config.DEPOT, s.mutations)
        try:
            r = asyncio.run(traiter(s.ticket, variante, dossier, llm, journal))
            ok, raison = scenarios.juger(s, dossier, r.diagnostic.statut, r.diff)
            ligne = {
                "succes": int(ok), "raison": raison, "statut": r.diagnostic.statut, "panne": 0,
                "etapes": r.etapes, "revisions": r.revisions, "verdict": r.verdict, "duree_s": r.duree_s,
                "categorie_plan": r.plan.categorie if r.plan else "", "sceau": r.sceau,
                "temoin_retenu": int(bool(r.temoin)) if variante == "complet" else "",
                "lignes_modifiees": sum(l[:1] in "+-" and l[:3] not in ("+++", "---") for l in r.diff.splitlines()),
            }
        except Exception as exc:  # une panne est un résultat, pas une raison d'arrêter le banc
            ok, ligne = False, {"succes": 0, "panne": 1, "raison": f"{type(exc).__name__}: {exc}"[:200], "statut": "panne"}
        finally:
            espace.supprimer(dossier)
        ligne |= {"scenario_id": s.id, "variante": variante, "repetition": rep, "modele": config.MODELE,
                  "statut_attendu": s.statut_attendu, "appels": llm.appels, "appels_echoues": llm.echecs,
                  "tokens": llm.total_tokens}
        with fichier.open("a", newline="", encoding="utf-8") as f:
            csv.DictWriter(f, CHAMPS).writerow(ligne)
        print(f"[{i}/{len(travaux)}, {(time.time() - debut) / 60:.0f} min] {s.id} {variante} #{rep} : "
              f"{'OK' if ok else 'KO'} ({ligne['raison']}) {llm.total_tokens} tokens", flush=True)


if __name__ == "__main__":
    main()
