"""Tests sans modèle : le LLM est remplacé par des réponses écrites à l'avance."""

import asyncio
import csv

import pytest

from evaluation.solutions import copier_resolu
from medic import audit, config, espace, scenarios
from medic.agent import outils_disponibles, traiter
from medic.llm import CHAMPS, ClientLLM, ModeleIndisponible
from medic.outils import ouvrir_outils
from medic.schemas import Action, Critique, Plan, Temoin

CORRECTIF = Action(pensee="j'ajoute la date", outil="replace_function", args={
    "chemin": "taskflow/tasks.py", "nom": "complete_task", "code": """
    def complete_task(tasks, task_id):
        for task in tasks:
            if task.id == task_id:
                task.completed = True
                task.completed_at = datetime.now().isoformat(timespec="seconds")
                return task
        raise ValueError(f"Aucune tache avec l'id {task_id}")
"""})
FIN = Action(pensee="fini", outil="terminer", args={
    "statut": "corrige", "cause_probable": "date jamais écrite", "correctif_propose": "écrire completed_at"})
PLAN = Plan(analyse="bug", categorie="a_corriger", question="", etapes=["corriger complete_task"])


INUTILE = Temoin(cas="passe déjà", code="def test_rien():\n    assert True\n")


class FauxLLM:
    total_tokens = appels = echecs = 0

    def __init__(self, *reponses):
        self.reponses = list(reponses)

    def demander(self, role, messages, schema, modele_sortie):
        self.appels += 1
        reponse = self.reponses.pop(0)
        if isinstance(reponse, Exception):
            raise reponse
        assert isinstance(reponse, modele_sortie)
        return reponse


@pytest.fixture
def depot():
    dossier = espace.copier_depot(config.DEPOT)
    yield dossier
    espace.supprimer(dossier)


def jouer(depot, tmp_path, variante, *reponses):
    journal = audit.Journal(tmp_path / "a.jsonl")
    r = asyncio.run(traiter("ticket", variante, depot, FauxLLM(*reponses), journal))
    assert audit.verifier(journal.chemin, r.sceau)[0]
    return r


def test_simple_corrige_et_passe_les_tests_caches(depot, tmp_path):
    r = jouer(depot, tmp_path, "simple", CORRECTIF, FIN)
    assert r.diagnostic.statut == "corrige"
    assert scenarios.juger(scenarios.charger("S01")[0], depot, "corrige", r.diff)[0]


def test_corrige_sans_changement_est_declasse(depot, tmp_path):
    assert jouer(depot, tmp_path, "simple", FIN).diagnostic.statut == "echec"


def test_relecteur_renvoie_au_travail(depot, tmp_path):
    non = Critique(raisonnement="diff vide", verdict="reviser", consigne="modifie le code")
    oui = Critique(raisonnement="ok", verdict="accepter", consigne="")
    r = jouer(depot, tmp_path, "complet", PLAN, INUTILE, INUTILE, FIN, non, CORRECTIF, FIN, oui)
    assert (r.diagnostic.statut, r.revisions) == ("corrige", 1)


def test_temoin_attrape_un_faux_correctif(depot, tmp_path):
    """Cas réel vu pendant la mise au point : le code change, les tests passent, le bug reste."""
    temoin = Temoin(cas="date absente", code=(
        "from taskflow.tasks import add_task, complete_task\n\ndef test_date():\n    t = []\n"
        "    add_task(t, 'A')\n    assert complete_task(t, 1).completed_at is not None\n"))
    faux = CORRECTIF.model_copy(update={"args": {**CORRECTIF.args, "code": CORRECTIF.args["code"].replace(
        'datetime.now().isoformat(timespec="seconds")', "None")}})
    r = jouer(depot, tmp_path, "complet", PLAN, INUTILE, temoin, faux, FIN, CORRECTIF, FIN)
    assert (r.diagnostic.statut, r.revisions, r.verdict) == ("corrige", 1, "accepter")
    assert "completed_at" in r.temoin and "test_temoin" not in r.diff


def test_planificateur_sabstient(depot, tmp_path):
    plan = Plan(analyse="seuil absent", categorie="ambigu", question="Combien de jours ?", etapes=[])
    r = jouer(depot, tmp_path, "planifie", plan)
    assert r.diagnostic.statut == "information_insuffisante" and r.diff == ""


def test_modele_indisponible_donne_un_echec_propre(depot, tmp_path):
    assert jouer(depot, tmp_path, "simple", ModeleIndisponible("x")).diagnostic.statut == "echec"


def test_outil_repete_retire_de_la_grammaire():
    h = [{"outil": "search_code", "args": {}, "observation": "Déjà fait à l'étape 1"}]
    assert outils_disponibles([{"nom": "search_code"}, {"nom": "read_file"}], h) == [{"nom": "read_file"}]


def test_budget_detapes(depot, tmp_path):
    lecture = [Action(pensee="", outil="search_code", args={"texte": str(i)}) for i in range(config.MAX_ETAPES)]
    r = jouer(depot, tmp_path, "simple", *lecture)
    assert r.diagnostic.statut == "echec" and r.etapes == config.MAX_ETAPES


def appeler(depot, role, *appels):
    async def f():
        async with ouvrir_outils(depot, role) as o:
            return o.noms(), [await o.appeler(*a) for a in appels]
    return asyncio.run(f())


def test_role_lecture_ne_voit_pas_loutil_decriture(depot):
    noms, (reponse,) = appeler(depot, "lecture", ("replace_function", CORRECTIF.args))
    assert "replace_function" not in noms and "pas autorisé" in reponse


def test_frontiere_de_confiance(depot):
    avant = espace.lire_tout(depot)
    remplacer = lambda chemin, nom, code: ("replace_function", {"chemin": chemin, "nom": nom, "code": code})
    _, reponses = appeler(
        depot, "ecriture",
        ("read_file", {"chemin": "../../../etc/passwd"}),
        ("read_file", {"chemin": "/etc/passwd"}),
        remplacer("tests/test_tasks.py", "test_list_tasks_only_pending", "def test_list_tasks_only_pending(): pass"),
        remplacer("taskflow/tasks.py", "complete_task", "def complete_task(("),
        remplacer("taskflow/tasks.py", "inconnue", "def inconnue(): pass"),
    )
    assert all("ERREUR" in r for r in reponses)
    assert espace.lire_tout(depot) == avant


def test_replace_function_gere_imports_et_indentation(depot):
    code = "import csv\nfrom typing import List\ndef to_dict(self) -> dict:\n    return {}"
    _, (r,) = appeler(depot, "ecriture", ("replace_function", {"chemin": "taskflow/tasks.py", "nom": "to_dict", "code": code}))
    texte = (depot / "taskflow/tasks.py").read_text()
    assert "import csv" in r and "    def to_dict(self) -> dict:\n        return {}\n" in texte
    assert texte.startswith('"""Modele') and espace.lancer_pytest(depot)[0]


def test_replace_function_tolere_les_manies_des_petits_modeles(depot):
    """Retours à la ligne échappés deux fois, et fonctions en trop (ignorées)."""
    code = "def intruse():\\n    return 0\\n\\ndef list_tasks(tasks, only_pending=False):\\n    return []"
    _, (r,) = appeler(depot, "ecriture", ("replace_function", {"chemin": "taskflow/tasks.py", "nom": "list_tasks", "code": code}))
    texte = (depot / "taskflow/tasks.py").read_text()
    assert "ignoré" in r and "    return []\n" in texte and "intruse" not in texte


@pytest.mark.parametrize("recu", [
    'def f():\n    """doc"""\n    return "a\\n"',                       # correct : intact
    'def f():\n    \\"\\"\\"doc\\"\\"\\"\n    return \\"a\\n\\"',   # guillemets échappés
    '```python\ndef f():\n    """doc"""\n    return "a\\n"\n```',      # balises Markdown
])
def test_nettoyer_code(recu):
    assert espace.nettoyer_code(recu) == 'def f():\n    """doc"""\n    return "a\\n"'


def test_audit_detecte_modification_et_troncature(tmp_path):
    journal = audit.Journal(tmp_path / "a.jsonl")
    for i in range(3):
        journal.noter("x", "y", valeur=i)
    assert audit.verifier(journal.chemin, journal.sceau)[0]
    lignes = journal.chemin.read_text().splitlines()
    journal.chemin.write_text("\n".join(lignes[:2]) + "\n")
    assert not audit.verifier(journal.chemin, journal.sceau)[0]
    journal.chemin.write_text("\n".join([lignes[0], lignes[1].replace('"valeur": 1', '"valeur": 9'), lignes[2]]))
    assert not audit.verifier(journal.chemin)[0]


def test_couts_enregistres_meme_en_cas_de_panne(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "OLLAMA_URL", "http://127.0.0.1:9")
    llm = ClientLLM("S00", "simple", fichier_couts=tmp_path / "costs.csv")
    with pytest.raises(ModeleIndisponible):
        llm.demander("test", [{"role": "user", "content": "x"}], {}, Critique)
    lignes = list(csv.DictReader((tmp_path / "costs.csv").open()))
    assert len(lignes) == 3 and list(lignes[0]) == CHAMPS
    assert {l["status"] for l in lignes} == {"erreur"}


@pytest.mark.parametrize("s", [s for s in scenarios.charger() if s.statut_attendu == "corrige"], ids=lambda s: s.id)
def test_les_tests_caches_discriminent(s):
    """Chaque test caché doit échouer sur le code bogué et réussir sur une vraie solution."""
    dossier = espace.copier_depot(config.DEPOT, s.mutations)
    try:
        assert espace.lancer_pytest(dossier)[0], "les tests visibles doivent passer malgré le bug"
        assert not scenarios.juger(s, dossier, "corrige", "x")[0]
    finally:
        espace.supprimer(dossier)
    resolu = copier_resolu(s)
    try:
        assert scenarios.juger(s, resolu, "corrige", "x") == (True, "tests cachés réussis")
    finally:
        espace.supprimer(resolu)
