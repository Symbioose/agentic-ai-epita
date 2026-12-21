# Medic

Un agent qui traite les tickets d'incident de `taskflow`, le petit dépôt Python des TP. Il lit le ticket, cherche la cause, corrige le code dans une copie isolée, et doit **prouver** que le bug a disparu. Si le ticket est ambigu ou hors sujet, il s'abstient et dit pourquoi.

Tout tourne en local avec Ollama. Aucun appel à une API cloud.

Projet de fin de module « Agentification et motifs de conception agentiques », EPITA SCIA 2026, Emile Jouannet.

**Vidéo de démonstration (5 min 04) : [`demo/demo_medic.mp4`](demo/demo_medic.mp4).** Rapport : [`rapport/rapport.pdf`](rapport/rapport.pdf). Slides : [`slides/slides.pdf`](slides/slides.pdf).

## L'idée en une image

```
            ┌──────────────┐  ambigu / hors périmètre
 ticket ──▶ │ planificateur│ ───────────────────────────┐
            └──────┬───────┘                            │
                   ▼                                    ▼
            ┌──────────────┐   test qui doit     ┌────────────┐
            │  relecteur   │   échouer d'abord   │  constat   │
            │ (test témoin)│                     │(programme, │
            └──────┬───────┘                     │ sans LLM)  │
                   ▼                             └─────┬──────┘
            ┌──────────────┐   outils MCP              │
            │  exécutant   │ ◀────────────┐            ▼
            └──────┬───────┘   à revoir   │     ┌────────────┐
                   └──────────────────────┼───▶ │ relecteur  │ ──▶ réponse
                                          └──── │  (preuve)  │
                                                └────────────┘
```

Un relecteur qui se contente de lire un diff se laisse convaincre facilement. Ici, il écrit un test **avant** le correctif. Le programme vérifie que ce test échoue sur le code bogué, puis qu'il réussit après la correction.

## Trois variantes comparées

| Variante | Planificateur | Exécutant + outils MCP | Relecteur avec test témoin |
|---|:-:|:-:|:-:|
| `simple` | | ✓ | |
| `planifie` | ✓ | ✓ | |
| `complet` | ✓ | ✓ | ✓ |

Chaque variante ajoute un seul motif, ce qui permet de mesurer ce qu'il apporte et ce qu'il coûte.

| 75 exécutions par variante, modèle 4B | `simple` | `planifie` | `complet` |
|---|:-:|:-:|:-:|
| Succès | 56 % | 55 % | 48 % |
| Corrections annoncées à tort | 39 % | 36 % | 21 % |
| Tokens par exécution | 7 217 | 8 665 | 19 654 |

Avec un modèle de 27 milliards de paramètres, les trois variantes réussissent 14 tickets sur 15 (une répétition). Les résultats sont dans `resultats/` et commentés dans `rapport/rapport.pdf`.

## Lancer avec Docker

Prérequis : Docker, environ 8 Go de RAM libres et 15 Go de disque (image Ollama et modèles). Le premier lancement télécharge les poids.

```bash
docker compose build
docker compose run --rm medic scenarios                        # liste des scénarios
docker compose run --rm medic resoudre --scenario S01          # un ticket, variante complète
docker compose run --rm medic resoudre --scenario S03 --variante simple
```

Sans GPU, c'est lent : 2 à 8 minutes par ticket sur une machine à 10 cœurs. Sur Mac, Docker n'a pas accès au GPU, il vaut donc mieux laisser Ollama sur la machine (environ 2 minutes par ticket sur un M2 avec 8 Go de RAM) :

```bash
ollama pull qwen3.5:4b-q4_K_M && ollama pull qwen2.5-coder:3b
docker compose -f docker-compose.hote.yml run --rm medic resoudre --scenario S01
```

## Lancer sans Docker

Python 3.13 et Ollama installés :

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python -m medic resoudre --scenario S02
python -m medic resoudre --ticket "La commande list plante si le fichier n'existe pas"
python -m medic resoudre --scenario S01 --appliquer   # demande un « oui » avant de toucher au dépôt
```

## Relire une décision

Chaque exécution écrit un journal dans `sorties/audit/`. Les entrées sont chaînées par empreinte SHA-256 : modifier, supprimer ou couper une ligne se voit.

```bash
python -m medic audit sorties/audit/FICHIER.jsonl --markdown
python -m medic audit sorties/audit/FICHIER.jsonl --sceau EMPREINTE_AFFICHEE_A_LA_FIN
```

## Reproduire les résultats

```bash
python -m pytest                               # tests du projet, sans modèle
python -m evaluation.lancer --repetitions 5    # 15 scénarios x 3 variantes x 5 répétitions
python -m evaluation.analyser                  # tables et graphiques
python -m evaluation.analyser --dossier resultats/grand_modele && python -m evaluation.comparer
```

Le banc peut être interrompu : il reprend où il s'est arrêté. Pour tout refaire, choisir un autre dossier avec `--sortie`, puis l'analyser avec `--dossier`.

Les mesures publiées viennent d'une machine louée avec un GPU RTX A6000. Ollama et l'agent y tournaient ensemble, sans aucune API de modèle. Les 225 exécutions ont pris environ une heure. La puissance du GPU a été relevée avec `nvidia-smi` dans `puissance.csv` ; sans ce fichier, l'analyse suppose 20 W. Même avec une graine fixée, les réponses peuvent changer un peu selon la machine et la version d'Ollama.

## Organisation

| Chemin | Contenu |
|---|---|
| `medic/agent.py` | Le graphe LangGraph et les trois rôles |
| `medic/prompts.py` | Les consignes |
| `medic/serveur_mcp.py`, `medic/outils.py` | Serveur et client MCP, droits par rôle |
| `medic/llm.py` | Appels au modèle, reprises, secours, `costs.csv` |
| `medic/audit.py` | Journal d'audit chaîné |
| `medic/espace.py` | Copie isolée du dépôt et lancement des tests |
| `scenarios/` | 15 tickets, avec les tests cachés qui servent de juge |
| `evaluation/` | Banc d'évaluation, solutions de référence, analyse |
| `resultats/` | `costs.csv`, `executions.csv`, journaux, tables, figures |
| `resultats/grand_modele/` | Les 15 tickets avec un modèle de 27 milliards de paramètres (une répétition) |
| `resultats/mise_au_point/` | Essais de réglage sur S01 à S04, et première série interrompue sur Mac |
| `rapport/`, `slides/` | Rapport et présentation (PDF et sources LaTeX) |
| `demo/` | Vidéo de démonstration |
| `depot_taskflow/` | Le dépôt `taskflow` des TP, inchangé |

## Réglages

Par variables d'environnement, voir `medic/config.py` : `MEDIC_MODELE`, `MEDIC_MODELE_SECOURS`, `OLLAMA_HOST`, `MEDIC_MAX_ETAPES`, `MEDIC_TEMPERATURE`...
