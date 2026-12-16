# Plantage au démarrage quand le fichier de tâches est vide

Mon disque était plein et `tasks.json` s'est retrouvé vide (0 octet). Depuis, toutes les commandes plantent avec une `JSONDecodeError`. Un fichier vide devrait être traité comme une liste de tâches vide, comme quand le fichier n'existe pas.
