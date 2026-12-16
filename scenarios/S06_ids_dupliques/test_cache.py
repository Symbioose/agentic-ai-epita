"""Tests cachés : jamais montrés à l'agent, ils servent de juge."""
from taskflow.tasks import add_task


def test_pas_de_doublon_apres_retrait():
    tasks = []
    for titre in "ABC":
        add_task(tasks, titre)
    tasks.pop(0)
    add_task(tasks, "D")
    ids = [t.id for t in tasks]
    assert len(ids) == len(set(ids))


def test_premier_id():
    assert add_task([], "A").id == 1
