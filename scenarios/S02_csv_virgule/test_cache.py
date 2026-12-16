"""Tests cachés : jamais montrés à l'agent, ils servent de juge."""
import csv

from taskflow.tasks import add_task
from taskflow.reports import export_csv


def lire(tmp_path, titre):
    tasks = []
    add_task(tasks, titre, due_date="2026-12-01")
    chemin = tmp_path / "e.csv"
    export_csv(tasks, str(chemin))
    with chemin.open(encoding="utf-8", newline="") as f:
        return list(csv.reader(f))


def test_virgule(tmp_path):
    assert lire(tmp_path, "Pain, lait")[1] == ["1", "Pain, lait", "2026-12-01", "False"]


def test_guillemets(tmp_path):
    assert lire(tmp_path, 'Lire "Dune", vite')[1][1] == 'Lire "Dune", vite'
