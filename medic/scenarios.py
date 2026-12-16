"""Chargement des scénarios et jugement objectif du résultat."""

import json
import shutil
from dataclasses import dataclass
from pathlib import Path

from medic import config, espace


@dataclass(frozen=True)
class Scenario:
    id: str
    titre: str
    statut_attendu: str
    mutations: list[dict]
    dossier: Path

    @property
    def ticket(self) -> str:
        return (self.dossier / "ticket.md").read_text(encoding="utf-8")


def charger(prefixe: str = "") -> list[Scenario]:
    scenarios = []
    for fichier in sorted(config.SCENARIOS.glob("*/scenario.json")):
        d = json.loads(fichier.read_text(encoding="utf-8"))
        if d["id"].lower().startswith(prefixe.lower()):
            scenarios.append(Scenario(d["id"], d["titre"], d["statut_attendu"], d["mutations"], fichier.parent))
    return scenarios


def juger(scenario: Scenario, dossier: Path, statut: str, diff: str) -> tuple[bool, str]:
    """Succès = bon statut ET preuve par les tests cachés (ou dépôt intact).

    Les tests cachés ne sont copiés dans l'espace qu'ici, une fois l'agent arrêté.
    """
    if statut != scenario.statut_attendu:
        return False, f"statut {statut} au lieu de {scenario.statut_attendu}"
    if scenario.statut_attendu != "corrige":
        return (not diff, "abstention correcte" if not diff else "le code a été modifié alors qu'il fallait s'abstenir")
    shutil.copy(scenario.dossier / "test_cache.py", dossier / "tests" / "test_cache.py")
    ok, sortie = espace.lancer_pytest(dossier)
    return ok, "tests cachés réussis" if ok else "tests cachés en échec : " + sortie.splitlines()[-1]
