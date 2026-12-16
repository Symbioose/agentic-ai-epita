"""Tests cachés : jamais montrés à l'agent, ils servent de juge."""
import json

from taskflow.cli import main


def test_due_enregistree(tmp_path):
    db = tmp_path / "t.json"
    main(["--db", str(db), "add", "Rendre", "--due", "2026-12-20"])
    assert json.loads(db.read_text())[0]["due_date"] == "2026-12-20"


def test_sans_due(tmp_path):
    db = tmp_path / "t.json"
    main(["--db", str(db), "add", "Rendre"])
    assert json.loads(db.read_text())[0]["due_date"] is None
