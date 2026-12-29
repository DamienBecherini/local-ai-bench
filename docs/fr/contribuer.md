# Contribuer

*English: [CONTRIBUTING.md](../../CONTRIBUTING.md)*

Merci de vouloir aider. Il y a quatre façons, de la plus simple à la plus longue. Une demande de
fusion imparfaite est la bienvenue : je la termine avec vous.

## 1. Envoyer vos résultats

Le plus utile, et cela prend dix minutes. Lancez les épreuves, puis `python bench.py report`, relisez
la page, et collez-la dans un
[nouveau ticket](https://github.com/DamienBecherini/local-ai-bench/issues/new). Aucun nom de personne
n'est demandé, et le banc n'en écrit aucun.

Ce que je n'ai pas pu essayer est ce qui me manque le plus : macOS, Windows 10, une carte AMD ou
Intel, un autre moteur que le mien, un autre outil d'agent qu'OpenCode.

## 2. Dire ce qui casse

Un ticket avec la commande tapée, ce qui s'est affiché, votre système et votre version de Python.

## 3. Ajouter un test au banc

Un test, ici, est une tâche de l'épreuve office ou un document de l'épreuve vision. Trois règles :

- **Un programme peut le vérifier.** Une fonction sait distinguer un bon résultat d'un mauvais. Aucun
  modèle ne note quoi que ce soit ici.
- **Des données inventées.** Aucune vraie personne, aucun vrai document.
- **Le banc lui-même ne demande que Python.** L'outil dont votre tâche a besoin (un navigateur, une
  suite bureautique...) va dans le bac à sable, pas sur l'ordinateur de la personne : voir plus bas.

Lancez ensuite `python -m unittest` (environ une minute, rien à installer). Les tests vous disent ce
qui manque, et ils tournent sous Windows, Linux et macOS pour chaque demande de fusion.

Un doute sur l'idée ? Ouvrez d'abord un ticket qui la dit en deux lignes.

### Une tâche de l'épreuve office

Les nouvelles tâches vont dans le jeu `fr-2` (créez-le si vous êtes la première personne) : `fr-1` est
publié et reste tel quel, parce que les résultats se comparent sur lui. Un jeu, c'est deux fichiers,
et `fr-1` donne vingt-quatre exemples de chacun.

1. **La tâche**, dans `data/office/fr-2/tasks.json` : la demande tapée à l'outil d'agent (`prompt`),
   les fichiers de départ, le niveau (`simple`, `complex` ou `hard`). La demande nomme le fichier à
   produire et son format : un modèle ne doit pas avoir à deviner ce qui est vérifié.
2. **Sa vérification**, dans `localbench/tasks/fr_2.py` : une fonction qui reçoit ce que l'agent a
   laissé (les fichiers avant, les fichiers après, son dernier message) et rend des critères
   `(nom, réussi, détail)`, et sa ligne dans `CHECKS`. Acceptez toutes les bonnes façons d'écrire la
   réponse.
3. **Un test**, dans `tests/test_office.py` : un bon résultat passe, ne rien faire échoue.

Si vous le pouvez, donnez la tâche à un vrai modèle, une fois, et dites dans la demande de fusion
lequel et s'il l'a réussie.

**Une tâche qui a besoin d'un outil.** Ajoutez l'outil comme option de l'image du bac à sable
(`sandbox/Dockerfile`, comme `BROWSER=chromium` aujourd'hui), nommez-le dans la tâche
(`"needs": ["browser"]`), et dites dans `OFFERS` ([tasks/tools.py](../../localbench/tasks/tools.py))
comment on le trouve. Qui n'a pas construit l'image avec cette option voit la tâche sautée, et le
reste tourne. Logiciel libre seulement.

### Un document de l'épreuve vision

Dans `data/vision/fr-2/cases.json` : l'image et son empreinte, la question, et les valeurs à trouver,
chacune avec son genre (`text`, `amount`, `number`, `date`, `day`, `month`, `time`). Vous fabriquez
l'image à partir de données inventées : pas le scan d'un vrai papier.

## 4. Ajouter un moteur, un outil d'agent ou un bac à sable

Un fichier, un adaptateur, et les épreuves ne changent pas :
[architecture.md](architecture.md) dit comment. Un bac à sable est le seul endroit où une erreur peut
nuire à la personne qui lance le banc : dites dans la demande de fusion comment vous l'avez essayé.

## Avant d'envoyer une demande de fusion

- `python -m unittest` passe sur votre ordinateur.
- La description dit ce que vous avez lancé, sur quel système, et ce que vous n'avez pas pu essayer.

Si un agent de code écrit pour vous, il lit [AGENTS.md](../../AGENTS.md). Votre contribution est
publiée sous la licence du projet ([MIT](../../LICENSE)).
