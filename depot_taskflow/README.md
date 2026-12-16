# taskflow

Petite bibliotheque Python de suivi de taches.

## Installation

    pip install -e .

## Usage en ligne de commande

    python -m taskflow.cli add "Preparer le TP1"
    python -m taskflow.cli list
    python -m taskflow.cli complete 1
    python -m taskflow.cli report
    python -m taskflow.cli export taches.csv

## Tests

    pytest tests/
