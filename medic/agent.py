"""Les trois variantes de l'agent, assemblées avec LangGraph.

    simple    : exécutant seul (boucle ReAct)
    planifie  : planificateur -> exécutant
    complet   : planificateur -> relecteur (test témoin) -> exécutant -> relecteur,
                avec retour à l'exécutant tant que la preuve manque

Chaque variante ajoute UN motif à la précédente. C'est ce qui permet de mesurer
ce que chacun apporte et ce qu'il coûte.
"""

import json
import time
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from medic import config, espace, prompts
from medic.audit import Journal
from medic.llm import ClientLLM, ModeleIndisponible
from medic.outils import Outils, ouvrir_outils
from medic.schemas import Action, Critique, Diagnostic, Plan, Temoin, schema_action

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
    temoin: str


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
    temoin: str = ""
    fichiers: dict[str, str] = field(default_factory=dict, repr=False)


def ecriture_reussie(h: dict) -> bool:
    return h["outil"] == "replace_function" and not h["observation"].startswith(("ERREUR", "Déjà fait"))


def rendre_historique(historique: list[dict], recents: int = 4) -> str:
    """Mémoire de travail : ne réinjecter que ce qui sert encore.

    Restent en entier les dernières observations et les fichiers lus depuis la
    dernière écriture. Le reste est résumé, et une version périmée d'un fichier
    n'est jamais remontrée.
    """
    derniere = max((i for i, h in enumerate(historique) if ecriture_reussie(h)), default=-1)
    lignes = []
    for i, h in enumerate(historique):
        a_jour = h["outil"] == "read_file" and i > derniere
        limite = 3500 if a_jour or i >= len(historique) - recents else 200
        observation = h["observation"]
        if len(observation) > limite:
            observation = observation[:limite] + " [...]"
        args = json.dumps(h["args"], ensure_ascii=False)
        lignes.append(f"[{i + 1}] {h['pensee'][:160]}\nAction : {h['outil']}({args})\nRésultat : {observation}")
    return "\n\n".join(lignes) or "(rien pour l'instant)"


def deja_fait(historique: list[dict], action: Action) -> int:
    """Repère les boucles : même action, sans écriture réussie entre-temps."""
    for i in range(len(historique), 0, -1):
        h = historique[i - 1]
        if (h["outil"], h["args"]) == (action.outil, action.args):
            return i
        if ecriture_reussie(h):
            return 0
    return 0


def outils_disponibles(catalogue: list[dict], historique: list[dict]) -> list[dict]:
    """Retire de la grammaire un outil que le modèle répète en boucle.

    Un refus le bloque pour un tour, deux refus jusqu'à la prochaine écriture.
    L'outil d'écriture n'est jamais bloqué plus d'un tour : c'est la sortie.
    """
    refus = Counter()
    for h in historique:
        if ecriture_reussie(h):
            refus.clear()
        elif h["observation"].startswith("Déjà fait"):
            refus[h["outil"]] += 1
    bloques = {nom for nom, n in refus.items() if n >= 2 and nom != "replace_function"}
    if historique and historique[-1]["observation"].startswith("Déjà fait"):
        bloques.add(historique[-1]["outil"])
    return [o for o in catalogue if o["nom"] not in bloques]


def lire_echec(sortie: str) -> str:
    """Garde les lignes utiles de pytest : l'assertion et les valeurs comparées."""
    utiles = [l for l in sortie.splitlines() if l.startswith(("E ", "FAILED", "ERROR"))]
    return "\n".join(utiles)[:900] or sortie[-600:]


class Agent:
    def __init__(self, variante: str, ticket: str, dossier: Path, llm: ClientLLM, journal: Journal,
                 lecture: Outils, ecriture: Outils):
        if variante not in VARIANTES:
            raise ValueError(f"Variante inconnue : {variante}")
        self.variante, self.ticket, self.dossier = variante, ticket, dossier
        self.llm, self.journal = llm, journal
        self.lecture, self.ecriture = lecture, ecriture
        self.avant = espace.lire_tout(dossier)

    async def lire_code(self) -> str:
        """Les modules de taskflow/, lus avec les droits de lecture seule."""
        noms = [n for n in self.avant if n.startswith("taskflow/") and self.avant[n].strip()]
        return "\n\n".join([f"--- {n}\n{await self.lecture.appeler('read_file', {'chemin': n})}" for n in noms])

    # --- Noeuds du graphe ---------------------------------------------------

    async def planifier(self, etat: Etat) -> Etat:
        plan = self.llm.demander("planificateur", [
            {"role": "system", "content": prompts.PLANIFICATEUR},
            {"role": "user", "content": f"Ticket :\n{self.ticket}\n\nCode actuel :\n{await self.lire_code()}"},
        ], Plan.model_json_schema(), Plan)
        self.journal.noter("planificateur", "plan", **plan.model_dump())
        if plan.categorie == "a_corriger":
            return {"plan": plan}
        statut = "information_insuffisante" if plan.categorie == "ambigu" else "hors_perimetre"
        return {"plan": plan, "diagnostic": Diagnostic(
            statut=statut, cause_probable=plan.analyse, correctif_propose=plan.question)}

    async def ecrire_temoin(self, etat: Etat) -> Etat:
        """Le relecteur écrit un test à partir du ticket ; le programme vérifie qu'il échoue
        bien sur le code actuel. Un test qui passe déjà, ou qui plante, ne prouve rien."""
        messages = [
            {"role": "system", "content": prompts.TEMOIN},
            {"role": "user", "content": f"Ticket :\n{self.ticket}\n\nCode actuel :\n{await self.lire_code()}"},
        ]
        for essai in (1, 2):
            temoin = self.llm.demander("relecteur", messages, Temoin.model_json_schema(), Temoin)
            passe, sortie = espace.essayer_test(self.dossier, temoin.code)
            echec = lire_echec(sortie)
            motif = ""
            if "def test_" not in temoin.code:
                motif = "le champ code doit contenir uniquement du Python, avec une fonction test_"
            elif passe:
                motif = "il réussit déjà sur le code bogué, donc il ne reproduit pas le problème"
            elif any(x in sortie for x in ("SyntaxError", "IndentationError", "ImportError", "ModuleNotFoundError",
                                          "NameError", "fixture '", "unexpected keyword")) or "no tests ran" in sortie:
                motif = f"il plante pour une autre raison que le bug :\n{echec}"
            self.journal.noter("relecteur", "test témoin", cas=temoin.cas, code=temoin.code, essai=essai,
                               retenu=not motif, motif=motif or f"échoue avant correctif :\n{echec}")
            if not motif:
                return {"temoin": temoin.code}
            messages += [{"role": "assistant", "content": temoin.model_dump_json()},
                         {"role": "user", "content": f"Test refusé : {motif}\nÉcris-en un meilleur."}]
        return {"temoin": ""}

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
        ], schema_action(outils_disponibles(self.ecriture.catalogue, historique)), Action)
        etapes = etat["etapes"] + 1

        if action.outil == "terminer":
            self.journal.noter("executant", "réponse finale", pensee=action.pensee, **action.args)
            return {"etapes": etapes, "diagnostic": Diagnostic(**action.args)}

        repete = deja_fait(historique, action)
        if repete:
            observation = f"Déjà fait à l'étape {repete} et rien n'a changé depuis : action non exécutée. Fais autre chose."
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
        if etat.get("temoin") and etat["diff"] and d.statut in ("corrige", "echec"):
            # Une preuve exécutable vaut mieux qu'un avis : pas d'appel au modèle ici.
            passe, sortie = espace.essayer_test(self.dossier, etat["temoin"])
            echec = "" if passe else lire_echec(sortie)
            self.journal.noter("relecteur", "preuve par le témoin", reussi=passe, sortie=echec)
            if passe:
                if etat["tests_ok"] and d.statut == "echec":
                    # Budget épuisé avant la conclusion, mais le correctif est prouvé.
                    d = Diagnostic(statut="corrige", cause_probable="Correctif validé par le test témoin")
                return {"verdict": "accepter", "consigne": "", "diagnostic": d}
            return {"verdict": "reviser", "revisions": etat["revisions"] + 1, "consigne": (
                "le problème du ticket est toujours là. Ce test échoue encore :\n"
                f"{etat['temoin']}\nRésultat :\n{echec}")}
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
        if etat.get("diagnostic"):
            return "certifier"
        return "ecrire_temoin" if self.variante == "complet" else "agir"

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
            suites = ["certifier", "ecrire_temoin" if self.variante == "complet" else "agir"]
            g.add_conditional_edges("planifier", self.apres_plan, suites)
        if self.variante == "complet":
            g.add_node("ecrire_temoin", self.ecrire_temoin)
            g.add_edge("ecrire_temoin", "agir")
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
        temoin=etat.get("temoin", ""),
        fichiers={n: t for n, t in apres.items() if agent.avant.get(n) != t},
    )
