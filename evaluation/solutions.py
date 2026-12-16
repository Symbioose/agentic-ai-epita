"""Une solution de référence par scénario à corriger.

Sert à deux choses : vérifier que les tests cachés jugent bien, et mesurer après
coup si les tests témoins écrits par le relecteur étaient justes.
"""

from pathlib import Path

from medic import config, espace
from medic.scenarios import Scenario

_A_LA_MAIN = {
    "S01": {"chemin": "taskflow/tasks.py", "avant": "            task.completed = True\n",
            "apres": "            task.completed = True\n            task.completed_at = datetime.now().isoformat()\n"},
    "S02": {"chemin": "taskflow/reports.py",
            "avant": "        f.write(\"id,title,due_date,completed\\n\")\n        for task in tasks:\n            f.write(f\"{task.id},{task.title},{task.due_date or ''},{task.completed}\\n\")",
            "apres": "        import csv\n        w = csv.writer(f, lineterminator=\"\\n\")\n        w.writerow([\"id\", \"title\", \"due_date\", \"completed\"])\n        for task in tasks:\n            w.writerow([task.id, task.title, task.due_date or '', task.completed])"},
    "S05": {"chemin": "taskflow/storage.py", "avant": "    if not file_path.exists():",
            "apres": "    if not file_path.exists() or file_path.stat().st_size == 0:"},
    "S12": {"chemin": "taskflow/tasks.py", "avant": "    new_task = Task(",
            "apres": "    if not title.strip():\n        raise ValueError(\"titre vide\")\n    new_task = Task("},
    "S13": [
        {"chemin": "taskflow/cli.py", "avant": "    list_parser.add_argument(\"--pending-only\", action=\"store_true\")\n",
         "apres": "    list_parser.add_argument(\"--pending-only\", action=\"store_true\")\n    list_parser.add_argument(\"--overdue\", action=\"store_true\")\n"},
        {"chemin": "taskflow/cli.py", "avant": "        for task in list_tasks(tasks, only_pending=args.pending_only):\n",
         "apres": "        from datetime import date\n        for task in list_tasks(tasks, only_pending=args.pending_only):\n"
                  "            if args.overdue and (task.completed or not task.due_date or task.due_date >= date.today().isoformat()):\n"
                  "                continue\n"},
    ],
    "S14": {"chemin": "taskflow/tasks.py",
            "avant": "    if only_pending:\n        return [t for t in tasks if not t.completed]\n    return list(tasks)\n",
            "apres": "    gardees = [t for t in tasks if not (only_pending and t.completed)]\n"
                     "    return sorted(gardees, key=lambda t: (t.due_date is None, t.due_date or \"\"))\n"},
    "S15": {"chemin": "taskflow/reports.py", "avant": "        \"pending\": len([t for t in tasks if not t.completed]),\n",
            "apres": "        \"pending\": len([t for t in tasks if not t.completed]),\n"
                     "        \"overdue\": len([t for t in tasks if not t.completed and t.due_date\n"
                     "                        and t.due_date < datetime.now().date().isoformat()]),\n"},
}


def copier_resolu(s: Scenario) -> Path:
    """Copie du dépôt où le ticket est résolu correctement."""
    dossier = espace.copier_depot(config.DEPOT, s.mutations)
    solutions = _A_LA_MAIN.get(s.id[:3]) or {
        "chemin": s.mutations[0]["fichier"], "avant": s.mutations[0]["apres"], "apres": s.mutations[0]["avant"]}
    for solution in solutions if isinstance(solutions, list) else [solutions]:
        fichier = dossier / solution["chemin"]
        texte = fichier.read_text(encoding="utf-8")
        assert texte.count(solution["avant"]) == 1, s.id
        fichier.write_text(texte.replace(solution["avant"], solution["apres"]), encoding="utf-8")
    return dossier
