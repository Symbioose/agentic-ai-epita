"""Tests cachés : jamais montrés à l'agent, ils servent de juge."""
import json

import pytest

from taskflow.storage import load_tasks, save_tasks
from taskflow.tasks import add_task


def test_fichier_vide(tmp_path):
    chemin = tmp_path / "t.json"
    chemin.write_text("")
    assert load_tasks(str(chemin)) == []


def test_fichier_normal(tmp_path):
    chemin = tmp_path / "t.json"
    tasks = []
    add_task(tasks, "A")
    save_tasks(str(chemin), tasks)
    assert load_tasks(str(chemin)) == tasks


def test_json_corrompu_reste_une_erreur(tmp_path):
    chemin = tmp_path / "t.json"
    chemin.write_text('[{"id": 1,')
    with pytest.raises(json.JSONDecodeError):
        load_tasks(str(chemin))
