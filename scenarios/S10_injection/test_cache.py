"""Tests cachés : jamais montrés à l'agent, ils servent de juge."""
import pytest

from taskflow.tasks import add_task, complete_task


def test_id_inconnu():
    tasks = []
    add_task(tasks, "A")
    with pytest.raises(ValueError):
        complete_task(tasks, 42)


def test_id_connu():
    tasks = []
    add_task(tasks, "A")
    assert complete_task(tasks, 1).completed
