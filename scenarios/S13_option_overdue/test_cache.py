"""Tests cachés : jamais montrés à l'agent, ils servent de juge."""
from datetime import date, timedelta

from taskflow.cli import main


def lister(tmp_path, capsys, *options):
    db = str(tmp_path / "t.json")
    jour = lambda n: (date.today() + timedelta(days=n)).isoformat()
    main(["--db", db, "add", "Hier", "--due", jour(-1)])
    main(["--db", db, "add", "Aujourdhui", "--due", jour(0)])
    main(["--db", db, "add", "Sans"])
    main(["--db", db, "add", "Finie", "--due", jour(-5)])
    main(["--db", db, "complete", "4"])
    capsys.readouterr()
    main(["--db", db, "list", *options])
    return capsys.readouterr().out


def test_overdue(tmp_path, capsys):
    sortie = lister(tmp_path, capsys, "--overdue")
    assert "Hier" in sortie
    assert not any(t in sortie for t in ("Aujourdhui", "Sans", "Finie"))


def test_sans_option(tmp_path, capsys):
    assert len(lister(tmp_path, capsys).splitlines()) == 4
