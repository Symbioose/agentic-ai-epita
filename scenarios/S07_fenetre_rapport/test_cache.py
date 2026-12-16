"""Tests cachés : jamais montrés à l'agent, ils servent de juge."""
from datetime import datetime, timedelta

from taskflow.reports import weekly_summary
from taskflow.tasks import Task


def tache(jours):
    return Task(1, "A", (datetime.now() - timedelta(days=jours)).isoformat())


def test_fenetre_de_sept_jours():
    assert weekly_summary([tache(3), tache(6)])["created"] == 2


def test_hors_fenetre():
    assert weekly_summary([tache(8)])["created"] == 0
