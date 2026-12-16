"""Tests cachés : jamais montrés à l'agent, ils servent de juge."""
import pytest

from taskflow.tasks import add_task


@pytest.mark.parametrize("titre", ["", "   "])
def test_titre_vide_refuse(titre):
    tasks = []
    with pytest.raises(ValueError):
        add_task(tasks, titre)
    assert tasks == []


def test_titre_normal():
    assert add_task([], "A").title == "A"
