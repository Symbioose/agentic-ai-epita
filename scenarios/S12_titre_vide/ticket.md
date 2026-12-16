# On peut créer des tâches sans titre

`add_task` accepte un titre vide ou composé uniquement d'espaces, et je me retrouve avec des lignes blanches dans la liste. Il faut lever une `ValueError` dans ces deux cas et ne rien ajouter à la liste.
