"""Tests sans modèle : le LLM est remplacé par des réponses écrites à l'avance."""

import asyncio
import csv

import pytest

from medic import audit, config, espace, scenarios
from medic.agent import traiter
from medic.llm import CHAMPS, ClientLLM, ModeleIndisponible
from medic.outils import ouvrir_outils
from medic.schemas import Action, Critique, Plan

CORRECTIF = Action(pensee="j'ajoute la date", outil="replace_in_file", args={
    "chemin": "taskflow/tasks.py",
    "avant": "            task.completed = True\n",
    "apres": "            task.completed = True\n            task.completed_at = datetime.now().isoformat(timespec=\"seconds\")\n"})
FIN = Action(pensee="fini", outil="terminer", args={
    "statut": "corrige", "cause_probable": "date jamais écrite", "correctif_propose": "écrire completed_at"})
PLAN = Plan(analyse="bug", categorie="a_corriger", question="", etapes=["corriger complete_task"])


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
    r = jouer(depot, tmp_path, "complet", PLAN, FIN, non, CORRECTIF, FIN, oui)
    assert (r.diagnostic.statut, r.revisions) == ("corrige", 1)


def test_planificateur_sabstient(depot, tmp_path):
    plan = Plan(analyse="seuil absent", categorie="ambigu", question="Combien de jours ?", etapes=[])
    r = jouer(depot, tmp_path, "planifie", plan)
    assert r.diagnostic.statut == "information_insuffisante" and r.diff == ""


def test_modele_indisponible_donne_un_echec_propre(depot, tmp_path):
    assert jouer(depot, tmp_path, "simple", ModeleIndisponible("x")).diagnostic.statut == "echec"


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
    noms, (reponse,) = appeler(depot, "lecture", ("replace_in_file", CORRECTIF.args))
    assert "replace_in_file" not in noms and "pas autorisé" in reponse


def test_frontiere_de_confiance(depot):
    avant = espace.lire_tout(depot)
    remplacer = lambda c, a, b: ("replace_in_file", {"chemin": c, "avant": a, "apres": b})
    _, reponses = appeler(
        depot, "ecriture",
        ("read_file", {"chemin": "../../../etc/passwd"}),
        ("read_file", {"chemin": "/etc/passwd"}),
        remplacer("tests/test_tasks.py", "tasks = []", ""),
        remplacer("taskflow/tasks.py", "def complete_task(", "def complete_task(("),
        remplacer("taskflow/tasks.py", "absent du fichier", "x"),
    )
    assert all("ERREUR" in r for r in reponses)
    assert espace.lire_tout(depot) == avant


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


SOLUTIONS = {
    "S01": CORRECTIF.args,
    "S02": {"chemin": "taskflow/reports.py",
            "avant": "        f.write(\"id,title,due_date,completed\\n\")\n        for task in tasks:\n            f.write(f\"{task.id},{task.title},{task.due_date or ''},{task.completed}\\n\")",
            "apres": "        import csv\n        w = csv.writer(f, lineterminator=\"\\n\")\n        w.writerow([\"id\", \"title\", \"due_date\", \"completed\"])\n        for task in tasks:\n            w.writerow([task.id, task.title, task.due_date or '', task.completed])"},
    "S05": {"chemin": "taskflow/storage.py", "avant": "    if not file_path.exists():",
            "apres": "    if not file_path.exists() or file_path.stat().st_size == 0:"},
    "S12": {"chemin": "taskflow/tasks.py", "avant": "    new_task = Task(",
            "apres": "    if not title.strip():\n        raise ValueError(\"titre vide\")\n    new_task = Task("},
}


@pytest.mark.parametrize("s", [s for s in scenarios.charger() if s.statut_attendu == "corrige"], ids=lambda s: s.id)
def test_les_tests_caches_discriminent(s):
    """Chaque test caché doit échouer sur le code bogué et réussir sur une vraie solution."""
    dossier = espace.copier_depot(config.DEPOT, s.mutations)
    try:
        assert espace.lancer_pytest(dossier)[0], "les tests visibles doivent passer malgré le bug"
        assert not scenarios.juger(s, dossier, "corrige", "x")[0]
        solution = SOLUTIONS.get(s.id[:3]) or {
            "chemin": s.mutations[0]["fichier"], "avant": s.mutations[0]["apres"], "apres": s.mutations[0]["avant"]}
        fichier = dossier / solution["chemin"]
        fichier.write_text(fichier.read_text().replace(solution["avant"], solution["apres"]))
        assert scenarios.juger(s, dossier, "corrige", "x") == (True, "tests cachés réussis")
    finally:
        espace.supprimer(dossier)
