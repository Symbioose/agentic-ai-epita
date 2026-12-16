"""Les trois variantes de l'agent, assemblées avec LangGraph.

    simple    : exécutant seul (boucle ReAct)
    planifie  : planificateur -> exécutant
    complet   : planificateur -> exécutant -> relecteur, avec retour possible

Chaque variante ajoute UN motif à la précédente. C'est ce qui permet de mesurer
ce que chacun apporte et ce qu'il coûte.
"""

import json
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from medic import config, espace, prompts
from medic.audit import Journal
from medic.llm import ClientLLM, ModeleIndisponible
from medic.outils import Outils, ouvrir_outils
from medic.schemas import Action, Critique, Diagnostic, Plan, schema_action

VARIANTES = ("simple", "planifie", "complet")


class Etat(TypedDict, total=False):
    plan: Plan | None
    historique: list[dict]
    etapes: int
    revisions: int
    consigne: str
    diagnostic: Diagnostic | None
    tests_ok: bool
    sortie_tests: str
    diff: str
    verdict: str


@dataclass
class Resultat:
    diagnostic: Diagnostic
    diff: str
    tests_ok: bool
    etapes: int
    revisions: int
    verdict: str
    plan: Plan | None
    tokens: int
    appels: int
    appels_echoues: int
    duree_s: float
    sceau: str
    fichiers: dict[str, str] = field(default_factory=dict, repr=False)


def rendre_historique(historique: list[dict], recents: int = 5) -> str:
    """Mémoire de travail : les dernières observations en entier, les anciennes résumées."""
    lignes = []
    for i, h in enumerate(historique):
        limite = 3500 if i >= len(historique) - recents else 200
        observation = h["observation"]
        if len(observation) > limite:
            observation = observation[:limite] + " [...]"
        args = json.dumps(h["args"], ensure_ascii=False)
        lignes.append(f"[{i + 1}] {h['pensee']}\nAction : {h['outil']}({args})\nRésultat : {observation}")
    return "\n\n".join(lignes) or "(rien pour l'instant)"


class Agent:
    def __init__(self, variante: str, ticket: str, dossier: Path, llm: ClientLLM, journal: Journal,
                 lecture: Outils, ecriture: Outils):
        if variante not in VARIANTES:
            raise ValueError(f"Variante inconnue : {variante}")
        self.variante, self.ticket, self.dossier = variante, ticket, dossier
        self.llm, self.journal = llm, journal
        self.lecture, self.ecriture = lecture, ecriture
        self.avant = espace.lire_tout(dossier)

    # --- Noeuds du graphe ---------------------------------------------------

    async def planifier(self, etat: Etat) -> Etat:
        carte = await self.lecture.appeler("outline", {})
        plan = self.llm.demander("planificateur", [
            {"role": "system", "content": prompts.PLANIFICATEUR},
            {"role": "user", "content": f"Ticket :\n{self.ticket}\n\nCarte du dépôt :\n{carte}"},
        ], Plan.model_json_schema(), Plan)
        self.journal.noter("planificateur", "plan", **plan.model_dump())
        if plan.categorie == "a_corriger":
            return {"plan": plan}
        statut = "information_insuffisante" if plan.categorie == "ambigu" else "hors_perimetre"
        return {"plan": plan, "diagnostic": Diagnostic(
            statut=statut, cause_probable=plan.analyse, correctif_propose=plan.question)}

    async def agir(self, etat: Etat) -> Etat:
        historique = etat["historique"]
        message = f"Ticket :\n{self.ticket}\n"
        if etat.get("plan") and etat["plan"].etapes:
            message += "\nPlan proposé :\n" + "\n".join(f"- {e}" for e in etat["plan"].etapes) + "\n"
        message += f"\nHistorique :\n{rendre_historique(historique)}\n"
        if etat.get("consigne"):
            message += f"\nLe relecteur a refusé ta réponse. À corriger : {etat['consigne']}\n"
        message += f"\nIl te reste {config.MAX_ETAPES - etat['etapes']} tours. Prochaine action ?"

        action = self.llm.demander("executant", [
            {"role": "system", "content": prompts.EXECUTANT.format(outils=self.ecriture.description())},
            {"role": "user", "content": message},
        ], schema_action(self.ecriture.catalogue), Action)
        etapes = etat["etapes"] + 1

        if action.outil == "terminer":
            self.journal.noter("executant", "réponse finale", pensee=action.pensee, **action.args)
            return {"etapes": etapes, "diagnostic": Diagnostic(**action.args)}

        precedent = historique[-1] if historique else None
        if precedent and (precedent["outil"], precedent["args"]) == (action.outil, action.args):
            observation = "Action identique à la précédente, non exécutée. Fais autre chose ou termine."
        else:
            observation = await self.ecriture.appeler(action.outil, action.args)
        self.journal.noter("executant", f"outil {action.outil}", pensee=action.pensee,
                           arguments=action.args, observation=observation)
        return {"etapes": etapes, "historique": [*historique, {**action.model_dump(), "observation": observation}]}

    async def certifier(self, etat: Etat) -> Etat:
        """Pas de LLM ici : le programme constate, il ne croit pas l'agent sur parole."""
        diagnostic = etat.get("diagnostic") or Diagnostic(
            statut="echec", cause_probable=f"Budget de {config.MAX_ETAPES} étapes épuisé")
        diff = espace.calculer_diff(self.avant, espace.lire_tout(self.dossier))
        tests_ok, sortie = espace.lancer_pytest(self.dossier)
        self.journal.noter("programme", "constat", statut_annonce=diagnostic.statut,
                           tests_ok=tests_ok, diff=diff or "(aucun changement)", tests=sortie[-1500:])
        return {"diagnostic": diagnostic, "diff": diff, "tests_ok": tests_ok, "sortie_tests": sortie}

    async def critiquer(self, etat: Etat) -> Etat:
        d = etat["diagnostic"]
        modifies = [l[6:] for l in etat["diff"].splitlines() if l.startswith("+++ b/")]
        code = "\n\n".join([f"--- {nom}\n{await self.lecture.appeler('read_file', {'chemin': nom})}" for nom in modifies])
        critique = self.llm.demander("relecteur", [
            {"role": "system", "content": prompts.CRITIQUE},
            {"role": "user", "content": (
                f"Ticket :\n{self.ticket}\n\nRéponse de l'exécutant : {d.statut}\n{d.cause_probable}\n{d.correctif_propose}\n\n"
                f"Diff :\n{etat['diff'] or '(aucun changement)'}\n\nCode après modification :\n{code or '(inchangé)'}\n\n"
                f"Tests existants : {'réussis' if etat['tests_ok'] else 'en échec'}\n{etat['sortie_tests'][-800:]}")},
        ], Critique.model_json_schema(), Critique)
        self.journal.noter("relecteur", "critique", **critique.model_dump())
        if critique.verdict == "accepter":
            return {"verdict": "accepter", "consigne": ""}
        return {"verdict": "reviser", "consigne": critique.consigne, "revisions": etat["revisions"] + 1}

    # --- Transitions ---------------------------------------------------------

    def apres_plan(self, etat: Etat) -> str:
        return "certifier" if etat.get("diagnostic") else "agir"

    def apres_action(self, etat: Etat) -> str:
        return "certifier" if etat.get("diagnostic") or etat["etapes"] >= config.MAX_ETAPES else "agir"

    def apres_constat(self, etat: Etat) -> str:
        return "critiquer" if self.variante == "complet" else END

    def apres_critique(self, etat: Etat) -> str:
        if (etat["verdict"] == "accepter" or etat["revisions"] > config.MAX_REVISIONS
                or etat["etapes"] >= config.MAX_ETAPES):
            return END
        return "reprendre"

    async def reprendre(self, etat: Etat) -> Etat:
        return {"diagnostic": None}

    def graphe(self):
        g = StateGraph(Etat)
        g.add_node("agir", self.agir)
        g.add_node("certifier", self.certifier)
        g.add_conditional_edges("agir", self.apres_action, ["agir", "certifier"])
        if self.variante == "simple":
            g.add_edge(START, "agir")
        else:
            g.add_node("planifier", self.planifier)
            g.add_edge(START, "planifier")
            g.add_conditional_edges("planifier", self.apres_plan, ["agir", "certifier"])
        if self.variante == "complet":
            g.add_node("critiquer", self.critiquer)
            g.add_node("reprendre", self.reprendre)
            g.add_conditional_edges("certifier", self.apres_constat, ["critiquer", END])
            g.add_conditional_edges("critiquer", self.apres_critique, ["reprendre", END])
            g.add_edge("reprendre", "agir")
        else:
            g.add_edge("certifier", END)
        return g.compile()


async def traiter(ticket: str, variante: str, dossier: Path, llm: ClientLLM, journal: Journal) -> Resultat:
    """Traite un ticket dans une copie isolée du dépôt."""
    debut = time.perf_counter()
    journal.noter("programme", "ticket reçu", variante=variante, modele=config.MODELE, ticket=ticket)
    # Deux connexions MCP aux droits différents : seul l'exécutant peut écrire.
    async with ouvrir_outils(dossier, "lecture") as lecture, ouvrir_outils(dossier, "ecriture") as ecriture:
        journal.noter("programme", "droits accordés", lecture=lecture.noms(), ecriture=ecriture.noms())
        agent = Agent(variante, ticket, dossier, llm, journal, lecture, ecriture)
        depart: Etat = {"historique": [], "etapes": 0, "revisions": 0, "consigne": "", "verdict": ""}
        etat = dict(depart)
        try:
            async for etat in agent.graphe().astream(depart, {"recursion_limit": 100}, stream_mode="values"):
                pass
        except ModeleIndisponible as exc:
            # Dégradation propre : on rend ce qu'on a, avec un statut honnête.
            journal.noter("programme", "modèle indisponible", erreur=str(exc))
            etat["diagnostic"] = Diagnostic(statut="echec", cause_probable=str(exc))
        apres = espace.lire_tout(dossier)
        diff = espace.calculer_diff(agent.avant, apres)

    diagnostic = etat.get("diagnostic") or Diagnostic(statut="echec", cause_probable="Aucune réponse")
    if diagnostic.statut == "corrige" and not (diff and etat.get("tests_ok")):
        diagnostic = diagnostic.model_copy(update={"statut": "echec"})
    diagnostic.fichiers_concernes = [l[6:] for l in diff.splitlines() if l.startswith("+++ b/")]
    journal.noter("programme", "décision finale", **diagnostic.model_dump())
    return Resultat(
        diagnostic=diagnostic, diff=diff, tests_ok=bool(etat.get("tests_ok")), etapes=etat["etapes"],
        revisions=etat["revisions"], verdict=etat.get("verdict", ""), plan=etat.get("plan"),
        tokens=llm.total_tokens, appels=llm.appels, appels_echoues=llm.echecs,
        duree_s=round(time.perf_counter() - debut, 2), sceau=journal.sceau,
        fichiers={n: t for n, t in apres.items() if agent.avant.get(n) != t},
    )
