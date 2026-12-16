"""Espace de travail isolé : l'agent n'agit jamais sur le dépôt d'origine."""

import ast
import difflib
import os
import shutil
import subprocess
import sys
import tempfile
import textwrap
from pathlib import Path

IGNORES = shutil.ignore_patterns(".git", "__pycache__", ".pytest_cache", "*.pyc")


def copier_depot(source: Path, mutations: list[dict] = ()) -> Path:
    """Copie le dépôt dans un dossier temporaire et y injecte les bugs du scénario."""
    destination = Path(tempfile.mkdtemp(prefix="medic-")).resolve() / "depot"
    shutil.copytree(source, destination, ignore=IGNORES)
    for mutation in mutations:
        fichier = destination / mutation["fichier"]
        texte = fichier.read_text(encoding="utf-8")
        if texte.count(mutation["avant"]) != 1:
            raise ValueError(f"Mutation inapplicable dans {mutation['fichier']}")
        fichier.write_text(
            texte.replace(mutation["avant"], mutation["apres"]), encoding="utf-8"
        )
    return destination


def supprimer(espace: Path) -> None:
    shutil.rmtree(espace.parent, ignore_errors=True)


def lire_tout(espace: Path) -> dict[str, str]:
    """Photo du dépôt, pour calculer ensuite ce que l'agent a changé."""
    return {
        p.relative_to(espace).as_posix(): p.read_text(encoding="utf-8")
        for p in sorted(espace.rglob("*"))
        if p.is_file() and p.suffix in {".py", ".md", ".toml"}
    }


def calculer_diff(avant: dict[str, str], apres: dict[str, str]) -> str:
    morceaux = []
    for nom in sorted(avant.keys() | apres.keys()):
        morceaux += difflib.unified_diff(
            avant.get(nom, "").splitlines(keepends=True),
            apres.get(nom, "").splitlines(keepends=True),
            f"a/{nom}",
            f"b/{nom}",
        )
    return "".join(morceaux)


def nettoyer_code(code: str) -> str:
    """Répare les manies des petits modèles : balises Markdown, échappements en double.

    On ne touche au code que s'il n'est pas du Python valide, et on ne garde une
    réparation que si elle le rend valide.
    """
    lignes = [l for l in code.strip("\n").splitlines() if not l.startswith("```")]
    code = textwrap.dedent("\n".join(lignes))
    guillemets = code.replace('\\"', '"').replace("\\'", "'")
    for candidat in (code, guillemets, guillemets.replace("\\\\n", "\\n"), guillemets.replace("\\n", "\n")):
        try:
            ast.parse(textwrap.dedent(candidat))
            return textwrap.dedent(candidat)
        except SyntaxError:
            continue
    return code


def essayer_test(espace: Path, code: str) -> tuple[bool, str]:
    """Exécute un test dans une copie jetable : il ne pollue pas le travail de l'agent."""
    copie = copier_depot(espace)
    try:
        (copie / "tests" / "test_temoin.py").write_text(nettoyer_code(code), encoding="utf-8")
        return lancer_pytest(copie, "tests/test_temoin.py")
    finally:
        supprimer(copie)


def lancer_pytest(espace: Path, cible: str = "tests", delai: int = 30) -> tuple[bool, str]:
    """Lance pytest dans un sous-processus, avec un environnement réduit au minimum.

    On ne transmet pas les variables de l'utilisateur : du code écrit par un
    modèle n'a aucune raison de voir d'éventuels secrets.
    """
    env = {
        "PATH": os.environ.get("PATH", ""),
        "PYTHONPATH": str(espace),
        "PYTHONDONTWRITEBYTECODE": "1",
    }
    commande = [sys.executable, "-m", "pytest", cible, "-q", "--tb=short", "-p", "no:cacheprovider"]
    try:
        resultat = subprocess.run(
            commande, cwd=espace, env=env, capture_output=True, text=True,
            timeout=delai, stdin=subprocess.DEVNULL,
        )
    except subprocess.TimeoutExpired:
        return False, f"Tests interrompus après {delai} s (boucle infinie ?)"
    return resultat.returncode == 0, (resultat.stdout + resultat.stderr).strip()
