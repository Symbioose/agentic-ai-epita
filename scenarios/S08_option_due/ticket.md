# L'option --due est ignorée

`python -m taskflow.cli add "Rendre le projet" --due 2026-12-20` crée bien la tâche, mais sa date d'échéance reste vide dans le fichier et dans l'export.
