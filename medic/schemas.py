"""Formats échangés entre les rôles. Tout est validé, rien n'est parsé à la main."""

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

Statut = Literal["corrige", "information_insuffisante", "hors_perimetre", "echec"]


class Action(BaseModel):
    """Une décision de l'exécutant : une pensée, un outil, ses arguments."""

    pensee: str
    outil: str
    args: dict[str, Any]


class Plan(BaseModel):
    model_config = ConfigDict(extra="forbid")

    analyse: str = Field(description="Ce que demande le ticket, en deux phrases maximum")
    categorie: Literal["a_corriger", "ambigu", "hors_perimetre"]
    question: str = Field(description="Si ambigu : la question à poser au demandeur. Sinon vide")
    etapes: list[str] = Field(description="Si a_corriger : 2 à 5 étapes concrètes. Sinon vide", max_length=5)


class Critique(BaseModel):
    model_config = ConfigDict(extra="forbid")

    raisonnement: str = Field(description="Le changement répond-il au ticket ? Trois phrases maximum")
    verdict: Literal["accepter", "reviser"]
    consigne: str = Field(description="Si reviser : le défaut précis à corriger. Sinon vide")


class Diagnostic(BaseModel):
    """Version du DiagnosticTicket des TP, avec les statuts utiles ici."""

    statut: Statut
    cause_probable: str
    correctif_propose: str = ""
    fichiers_concernes: list[str] = []


def schema_action(outils: list[dict]) -> dict:
    """Construit la grammaire JSON des actions à partir des outils découverts en MCP.

    Le serveur d'inférence contraint la génération avec ce schéma : le modèle ne
    peut pas inventer un outil ou oublier un argument.
    """
    def variante(nom: str, args: dict) -> dict:
        return {
            "type": "object",
            "properties": {
                "pensee": {"type": "string"},
                "outil": {"type": "string", "enum": [nom]},
                "args": args,
            },
            "required": ["pensee", "outil", "args"],
        }

    fin = {
        "type": "object",
        "properties": {
            "statut": {"type": "string", "enum": ["corrige", "information_insuffisante", "hors_perimetre"]},
            "cause_probable": {"type": "string"},
            "correctif_propose": {"type": "string"},
        },
        "required": ["statut", "cause_probable", "correctif_propose"],
    }
    branches = []
    for outil in outils:
        s = outil["schema"]
        proprietes = {k: {"type": v.get("type", "string")} for k, v in s.get("properties", {}).items()}
        branches.append(variante(outil["nom"], {
            "type": "object", "properties": proprietes, "required": list(proprietes),
        }))
    return {"anyOf": [*branches, variante("terminer", fin)]}
