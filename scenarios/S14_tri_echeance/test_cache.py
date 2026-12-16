"""Tests cachés : jamais montrés à l'agent, ils servent de juge."""
from taskflow.tasks import add_task, list_tasks


def test_tri_et_liste_dorigine_intacte():
    tasks = []
    for titre, echeance in (("sans", None), ("mars", "2026-03-01"), ("janvier", "2026-01-15"), ("sans2", None)):
        add_task(tasks, titre, due_date=echeance)
    assert [t.title for t in list_tasks(tasks)][:2] == ["janvier", "mars"]
    assert {t.title for t in list_tasks(tasks)[2:]} == {"sans", "sans2"}
    assert [t.title for t in tasks] == ["sans", "mars", "janvier", "sans2"]


def test_tri_avec_filtre():
    tasks = []
    add_task(tasks, "b", due_date="2026-02-01")
    add_task(tasks, "a", due_date="2026-01-01")
    assert [t.title for t in list_tasks(tasks, only_pending=True)] == ["a", "b"]
