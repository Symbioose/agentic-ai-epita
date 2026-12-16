"""Seul point de passage vers le modèle : chaque appel est compté, même raté."""

import csv
import hashlib
import json
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import TypeVar

import ollama
from pydantic import BaseModel, ValidationError

from medic import config

T = TypeVar("T", bound=BaseModel)

CHAMPS = [
    "timestamp", "scenario_id", "call_id", "model", "endpoint",
    "prompt_tokens", "completion_tokens", "total_tokens", "latency_ms",
    "status", "notes",
    # Champs ajoutés pour l'analyse
    "variante", "repetition", "role", "tentative", "prompt_text_hash",
]


class ModeleIndisponible(RuntimeError):
    """Ni le modèle principal ni celui de secours n'ont donné de réponse valide."""


@dataclass
class ClientLLM:
    scenario_id: str
    variante: str
    repetition: int = 0
    fichier_couts: Path = field(default_factory=lambda: config.SORTIES / "costs.csv")
    modeles: tuple[str, ...] = (config.MODELE, config.MODELE, config.MODELE_SECOURS)
    total_tokens: int = 0
    appels: int = 0
    echecs: int = 0

    def __post_init__(self):
        self._client = ollama.Client(host=config.OLLAMA_URL, timeout=config.DELAI_LLM)

    def demander(self, role: str, messages: list[dict], schema: dict, modele_sortie: type[T]) -> T:
        """Demande une réponse JSON conforme à `schema`.

        Stratégie de robustesse : modèle principal, puis un second essai avec
        l'erreur expliquée, puis le modèle de secours.
        """
        messages = list(messages)
        for tentative, modele in enumerate(self.modeles, 1):
            brut, erreur = self._appeler(role, messages, schema, modele, tentative, modele_sortie)
            if erreur is None:
                return modele_sortie.model_validate_json(brut)
            if brut:
                messages += [
                    {"role": "assistant", "content": brut[:1500]},
                    {"role": "user", "content": f"Réponse invalide : {erreur[:500]}\nRenvoie un JSON plus court et conforme."},
                ]
        raise ModeleIndisponible(f"Aucune réponse valide pour le rôle {role}")

    def _appeler(self, role, messages, schema, modele, tentative, modele_sortie):
        debut = time.perf_counter()
        prompt_tokens = completion_tokens = 0
        brut, erreur, statut = "", None, "ok"
        try:
            reponse = self._client.chat(
                model=modele,
                messages=messages,
                format=schema,
                # Le raisonnement passe par le champ « pensee », visible dans l'audit.
                think=False if modele.startswith("qwen3") else None,
                keep_alive="30m",
                options={
                    "temperature": config.TEMPERATURE,
                    "seed": 1000 * self.repetition + self.appels,
                    "num_ctx": config.NUM_CTX,
                    "num_predict": config.NUM_PREDICT,
                },
            )
            prompt_tokens = reponse.prompt_eval_count or 0
            completion_tokens = reponse.eval_count or 0
            brut = reponse.message.content or ""
            modele_sortie.model_validate_json(brut)
        except ValidationError as exc:
            statut, erreur = "json_invalide", str(exc)
        except Exception as exc:  # serveur absent, délai dépassé, modèle manquant...
            statut, erreur = "erreur", f"{type(exc).__name__}: {exc}"

        self.appels += 1
        self.echecs += statut != "ok"
        self.total_tokens += prompt_tokens + completion_tokens
        self._journaliser({
            "timestamp": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
            "scenario_id": self.scenario_id,
            "call_id": uuid.uuid4().hex[:12],
            "model": modele,
            "endpoint": "/api/chat",
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_tokens": prompt_tokens + completion_tokens,
            "latency_ms": round((time.perf_counter() - debut) * 1000),
            "status": statut,
            "notes": " ".join((erreur or "").split())[:200],
            "variante": self.variante,
            "repetition": self.repetition,
            "role": role,
            "tentative": tentative,
            "prompt_text_hash": hashlib.sha256(
                json.dumps(messages, ensure_ascii=False).encode()
            ).hexdigest()[:16],
        })
        return brut, erreur

    def _journaliser(self, ligne: dict) -> None:
        self.fichier_couts.parent.mkdir(parents=True, exist_ok=True)
        nouveau = not self.fichier_couts.exists()
        with self.fichier_couts.open("a", newline="", encoding="utf-8") as f:
            ecrivain = csv.DictWriter(f, fieldnames=CHAMPS)
            if nouveau:
                ecrivain.writeheader()
            ecrivain.writerow(ligne)
