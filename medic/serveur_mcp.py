"""Serveur MCP (stdio) : la frontière de confiance entre le modèle et le disque.

Lancé par medic.outils avec deux variables :
  MEDIC_ESPACE : dossier isolé, seul endroit accessible
  MEDIC_ROLE   : « lecture » ou « ecriture »

En rôle lecture, l'outil d'écriture n'est même pas déclaré : le planificateur et
le relecteur ne peuvent pas l'appeler, quoi que dise leur prompt.
"""

import ast
import os
import textwrap
from functools import wraps
from pathlib import Path

from mcp.server.mcpserver import MCPServer

from medic.espace import lancer_pytest, nettoyer_code

ESPACE = Path(os.environ["MEDIC_ESPACE"]).resolve()
ROLE = os.environ.get("MEDIC_ROLE", "lecture")
TAILLE_MAX = 20_000

serveur = MCPServer("taskflow", log_level="ERROR")


def chemin_sur(chemin: str) -> Path:
    """Refuse tout ce qui sort de l'espace, y compris via un lien symbolique."""
    cible = (ESPACE / chemin).resolve()
    if Path(chemin).is_absolute() or not cible.is_relative_to(ESPACE):
        raise ValueError("chemin hors de l'espace de travail")
    if not cible.is_file():
        raise ValueError(f"fichier introuvable : {chemin}")
    return cible


def erreurs_lisibles(fonction):
    """Une erreur devient une observation : l'agent peut la lire et se corriger."""
    @wraps(fonction)
    def enveloppe(*args, **kwargs):
        try:
            return fonction(*args, **kwargs)
        except (ValueError, OSError, SyntaxError) as exc:
            return f"ERREUR : {exc}"
    return enveloppe


@serveur.tool()
@erreurs_lisibles
def outline() -> str:
    """Carte du dépôt : fichiers, classes, fonctions et leur docstring."""
    lignes = []
    for fichier in sorted(ESPACE.rglob("*.py")):
        lignes.append(fichier.relative_to(ESPACE).as_posix())
        for noeud in ast.parse(fichier.read_text(encoding="utf-8")).body:
            if isinstance(noeud, (ast.FunctionDef, ast.ClassDef)):
                doc = (ast.get_docstring(noeud) or "").split("\n")[0]
                args = f"({ast.unparse(noeud.args)})" if isinstance(noeud, ast.FunctionDef) else ""
                lignes.append(f"  {noeud.name}{args} : {doc}".rstrip(" :"))
    return "\n".join(lignes)


@serveur.tool()
@erreurs_lisibles
def read_file(chemin: str) -> str:
    """Lit un fichier du dépôt (chemin relatif, ex. taskflow/tasks.py)."""
    return chemin_sur(chemin).read_text(encoding="utf-8")[:TAILLE_MAX]


@serveur.tool()
@erreurs_lisibles
def search_code(texte: str) -> str:
    """Cherche un texte exact dans les fichiers Python, renvoie fichier:ligne."""
    if not texte.strip():
        raise ValueError("texte vide")
    trouves = [
        f"{f.relative_to(ESPACE).as_posix()}:{i}: {ligne.strip()}"
        for f in sorted(ESPACE.rglob("*.py"))
        for i, ligne in enumerate(f.read_text(encoding="utf-8").splitlines(), 1)
        if texte in ligne
    ]
    return "\n".join(trouves[:40]) or "Aucun résultat"


@serveur.tool()
def run_tests() -> str:
    """Lance les tests existants et renvoie la sortie de pytest."""
    ok, sortie = lancer_pytest(ESPACE)
    return ("TESTS RÉUSSIS\n" if ok else "TESTS EN ÉCHEC\n") + sortie[-2500:]


@erreurs_lisibles
def replace_function(chemin: str, nom: str, code: str) -> str:
    """Remplace une fonction entière d'un module de taskflow/. `code` contient la fonction complète, précédée si besoin des lignes d'import à ajouter."""
    cible = chemin_sur(chemin)
    if not cible.is_relative_to(ESPACE / "taskflow") or cible.suffix != ".py":
        raise ValueError("écriture refusée : seuls les modules de taskflow/ sont modifiables, pas les tests")
    texte = cible.read_text(encoding="utf-8")
    anciennes = fonctions(ast.parse(texte), nom)
    if len(anciennes) != 1:
        raise ValueError(f"{len(anciennes)} fonction(s) nommée(s) {nom} dans {chemin}")

    source = nettoyer_code(code)
    try:
        propose = ast.parse(source)
    except SyntaxError as exc:
        raise ValueError(f"syntaxe Python invalide ligne {exc.lineno} de `code` : {exc.msg}") from exc
    imports = [n for n in propose.body if isinstance(n, (ast.Import, ast.ImportFrom))]
    proposees = fonctions(propose, nom)
    if len(proposees) != 1:
        raise ValueError(f"`code` doit contenir la fonction {nom} complète, une seule fois")
    ignores = len(propose.body) - len(imports) - 1

    ancienne, nouvelle = anciennes[0], proposees[0]
    debut = lambda n: min([n.lineno, *(d.lineno for d in n.decorator_list)]) - 1
    corps = textwrap.dedent("\n".join(source.splitlines()[debut(nouvelle):nouvelle.end_lineno]))
    lignes = texte.splitlines()
    if corps == textwrap.dedent("\n".join(lignes[debut(ancienne):ancienne.end_lineno])):
        raise ValueError("ce code est identique au code actuel : rien n'a changé")
    lignes[debut(ancienne):ancienne.end_lineno] = textwrap.indent(corps, " " * ancienne.col_offset).splitlines()

    presents = {ast.unparse(n) for n in ast.parse(texte).body if isinstance(n, (ast.Import, ast.ImportFrom))}
    ajouts = [ast.unparse(n) for n in imports if ast.unparse(n) not in presents]
    if ajouts:
        premier = next((n.lineno - 1 for n in ast.parse(texte).body
                        if isinstance(n, (ast.Import, ast.ImportFrom))), 0)
        lignes[premier:premier] = ajouts
    nouveau = "\n".join(lignes) + "\n"
    if len(nouveau) > TAILLE_MAX:
        raise ValueError("fichier trop gros")
    ast.parse(nouveau)
    cible.write_text(nouveau, encoding="utf-8")
    return f"{nom} remplacée dans {chemin}" + (
        f", imports ajoutés : {'; '.join(ajouts)}" if ajouts else "") + (
        ". Le reste de `code` a été ignoré : un appel par fonction" if ignores > 0 else "")


def fonctions(arbre: ast.AST, nom: str) -> list[ast.FunctionDef]:
    return [n for n in ast.walk(arbre) if isinstance(n, ast.FunctionDef) and n.name == nom]


if ROLE == "ecriture":
    serveur.tool()(replace_function)

if __name__ == "__main__":
    serveur.run("stdio")
