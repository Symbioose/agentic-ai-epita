"""Client MCP : découvre les outils du serveur et relaie les appels."""

import os
import sys
from contextlib import asynccontextmanager
from pathlib import Path

from mcp import Client, MCPError, StdioServerParameters

from medic.config import RACINE


class Outils:
    def __init__(self, client: Client, catalogue: list[dict]):
        self._client = client
        self.catalogue = catalogue

    def noms(self) -> list[str]:
        return [o["nom"] for o in self.catalogue]

    def description(self) -> str:
        return "\n".join(
            f"- {o['nom']}({', '.join(o['schema'].get('properties', {}))}) : {o['description']}"
            for o in self.catalogue
        )

    async def appeler(self, nom: str, args: dict) -> str:
        if nom not in self.noms():
            return f"ERREUR : l'outil {nom} n'est pas autorisé pour ce rôle"
        try:
            resultat = await self._client.call_tool(nom, args, read_timeout_seconds=60)
        except (MCPError, TimeoutError) as exc:
            return f"ERREUR : {exc}"
        return "\n".join(getattr(bloc, "text", "") for bloc in resultat.content)


@asynccontextmanager
async def ouvrir_outils(dossier: Path, role: str):
    """Démarre un serveur MCP limité à `dossier`, avec les droits de `role`."""
    parametres = StdioServerParameters(
        command=sys.executable,
        args=["-m", "medic.serveur_mcp"],
        cwd=str(RACINE),
        env={"PATH": os.environ.get("PATH", ""), "MEDIC_ESPACE": str(dossier), "MEDIC_ROLE": role},
    )
    async with Client(parametres) as client:
        liste = await client.list_tools()
        yield Outils(client, [
            {"nom": t.name, "description": t.description or "", "schema": t.input_schema} for t in liste.tools
        ])
