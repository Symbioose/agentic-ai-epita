"""Journal d'audit chaîné : un tiers peut relire les décisions et vérifier
qu'aucune ligne n'a été modifiée, supprimée ou déplacée après coup.

Chaque entrée contient l'empreinte SHA-256 de la précédente. Changer une ligne
casse donc toutes les suivantes. La dernière empreinte (le « sceau ») est aussi
gardée dans le résultat, ce qui permet de repérer une fin de fichier tronquée.
"""

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

GENESE = "0" * 64


def _empreinte(entree: dict) -> str:
    contenu = {k: v for k, v in entree.items() if k != "empreinte"}
    brut = json.dumps(contenu, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(brut.encode("utf-8")).hexdigest()


class Journal:
    def __init__(self, chemin: Path):
        self.chemin = chemin
        self.sceau = GENESE
        self.numero = 0
        chemin.parent.mkdir(parents=True, exist_ok=True)
        chemin.write_text("", encoding="utf-8")

    def noter(self, acteur: str, evenement: str, **details) -> None:
        self.numero += 1
        entree = {
            "n": self.numero,
            "heure": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
            "acteur": acteur,
            "evenement": evenement,
            "details": details,
            "precedente": self.sceau,
        }
        entree["empreinte"] = self.sceau = _empreinte(entree)
        with self.chemin.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entree, ensure_ascii=False) + "\n")


def lire(chemin: Path) -> list[dict]:
    return [json.loads(l) for l in chemin.read_text(encoding="utf-8").splitlines() if l]


def verifier(chemin: Path, sceau: str | None = None) -> tuple[bool, str]:
    """Recalcule toute la chaîne. Renvoie (intègre, explication)."""
    precedente = GENESE
    entrees = lire(chemin)
    for position, entree in enumerate(entrees, 1):
        if entree["n"] != position or entree["precedente"] != precedente:
            return False, f"Chaîne rompue à l'entrée {position}"
        if _empreinte(entree) != entree["empreinte"]:
            return False, f"Entrée {position} modifiée après coup"
        precedente = entree["empreinte"]
    if sceau is not None and precedente != sceau:
        return False, "Le sceau final ne correspond pas : journal tronqué ou remplacé"
    return True, f"{len(entrees)} entrées, chaîne intacte"


def en_markdown(chemin: Path) -> str:
    """Version lisible par quelqu'un qui ne connaît pas le code."""
    lignes = [f"# Journal d'audit : {chemin.stem}", ""]
    for e in lire(chemin):
        lignes.append(f"## {e['n']}. {e['acteur']} : {e['evenement']}")
        lignes.append(f"*{e['heure']}, empreinte `{e['empreinte'][:12]}`*\n")
        for cle, valeur in e["details"].items():
            if not isinstance(valeur, str):
                valeur = json.dumps(valeur, ensure_ascii=False)
            if "\n" in valeur:
                lignes.append(f"**{cle}**\n\n~~~\n{valeur}\n~~~\n")
            else:
                lignes.append(f"- **{cle}** : {valeur}")
        lignes.append("")
    return "\n".join(lignes)
