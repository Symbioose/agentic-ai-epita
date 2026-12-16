"""Tests cachés : jamais montrés à l'agent, ils servent de juge."""
from datetime import datetime

from taskflow.tasks import add_task, complete_task, list_tasks
from taskflow.reports import weekly_summary


def test_date_renseignee_et_lisible():
    tasks = []
    add_task(tasks, "A")
    tache = complete_task(tasks, 1)
    assert tache.completed is True
    assert abs((datetime.now() - datetime.fromisoformat(tache.completed_at)).total_seconds()) < 60


def test_rapport_compte_la_tache():
    tasks = []
    add_task(tasks, "A")
    complete_task(tasks, 1)
    assert weekly_summary(tasks)["completed"] == 1
