"""Réglages, tous modifiables par variable d'environnement."""

import os
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
DEPOT = Path(os.getenv("MEDIC_DEPOT", RACINE / "depot_taskflow"))
SCENARIOS = RACINE / "scenarios"
SORTIES = Path(os.getenv("MEDIC_SORTIES", RACINE / "sorties"))

OLLAMA_URL = os.getenv("OLLAMA_HOST", "http://localhost:11434")
MODELE = os.getenv("MEDIC_MODELE", "qwen3.5:4b-q4_K_M")
MODELE_SECOURS = os.getenv("MEDIC_MODELE_SECOURS", "qwen2.5-coder:3b")

TEMPERATURE = float(os.getenv("MEDIC_TEMPERATURE", "0.3"))
NUM_CTX = int(os.getenv("MEDIC_NUM_CTX", "8192"))
NUM_PREDICT = int(os.getenv("MEDIC_NUM_PREDICT", "900"))
DELAI_LLM = float(os.getenv("MEDIC_DELAI_LLM", "180"))

MAX_ETAPES = int(os.getenv("MEDIC_MAX_ETAPES", "12"))
MAX_REVISIONS = int(os.getenv("MEDIC_MAX_REVISIONS", "2"))
