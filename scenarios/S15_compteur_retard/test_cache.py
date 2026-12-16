"""Tests cachés : jamais montrés à l'agent, ils servent de juge."""
from datetime import date, timedelta

from taskflow.reports import weekly_summary
from taskflow.tasks import add_task, complete_task


def test_overdue():
    jour = lambda n: (date.today() + timedelta(days=n)).isoformat()
    tasks = []
    for n in (-1, -30, 0, 3):
        add_task(tasks, str(n), due_date=jour(n))
    add_task(tasks, "sans")
    complete_task(tasks, 2)
    resume = weekly_summary(tasks)
    assert resume["overdue"] == 1
    assert resume["pending"] == 4
