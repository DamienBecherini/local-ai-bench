# Contribuer

*English: [CONTRIBUTING.md](../../CONTRIBUTING.md)*

Merci de vouloir aider. Il y a quatre façons, de la plus simple à la plus longue. Si un agent de code
écrit pour vous, il lit [AGENTS.md](../../AGENTS.md) : les règles y sont, et ce sont les mêmes pour
vous.

## 1. Envoyer vos résultats

Le plus utile, et cela prend dix minutes. Lancez les épreuves, puis `python bench.py report`, relisez
la page, et collez-la dans un
[nouveau ticket](https://github.com/DamienBecherini/local-ai-bench/issues/new). Ou ajoutez les
fichiers `.json` de `my-results` par une demande de fusion, tels que le banc les a écrits, dans
`results/community/<carte et mémoire>/` (`rtx4070-12gb`, `m3-max-64gb`...). Aucun nom de personne
n'est demandé, et le banc n'en écrit aucun.

Ce que je n'ai pas pu essayer est ce qui me manque le plus : macOS, Windows 10, une carte AMD ou
Intel, un autre moteur que le mien, un autre outil d'agent qu'OpenCode.

## 2. Dire ce qui casse

Un ticket avec la commande tapée, ce qui s'est affiché, votre système et votre version de Python. Un
fichier de résultat aide : il contient votre matériel et vos chiffres, ni nom d'utilisateur ni chemin.

## 3. Ajouter un test au banc

Un test, ici, est une tâche de l'épreuve office ou un document de l'épreuve vision. Ouvrez d'abord un
ticket qui dit en deux lignes ce que la tâche montre d'un modèle : cela vous évite le travail quand
l'idée ne convient pas.

Trois règles disent ce qui convient :

- **Un programme peut le vérifier.** La tâche a un seul bon résultat, et une fonction sait distinguer
  un bon résultat d'un mauvais. Aucun modèle ne note quoi que ce soit ici.
- **Des données inventées.** Aucune vraie personne, aucun vrai document.
- **Un nouveau jeu.** Les jeux `fr-1` sont figés, parce que les résultats déjà publiés se comparent
  sur eux. Une nouvelle tâche va dans un nouveau jeu (`fr-2`, `en-1`...), que la personne choisit avec
  `data = "<jeu>"` dans la table `[office]` ou `[vision]` de `bench.toml`.

### Une tâche de l'épreuve office

1. `data/office/<jeu>/tasks.json` : la demande tapée à l'outil d'agent (`prompt`), les fichiers de
   départ (`files` pour le texte, `binary` pour les autres, chacun avec son empreinte), le niveau
   (`simple`, `complex` ou `hard`), et `"needs": ["browser"]` quand la vérification en a besoin. La
   demande nomme le fichier à produire et son format : un modèle ne doit pas avoir à deviner ce qui
   est vérifié.

   Une tâche d'un vrai cas d'usage peut avoir besoin d'un outil que le bac à sable n'a pas encore (une
   suite bureautique, un lecteur de PDF...). Ajoutez-le comme option de l'image (`sandbox/Dockerfile`,
   comme `BROWSER=chromium`), nommez-le dans `needs`, et dites dans `OFFERS`
   ([tasks/tools.py](../../localbench/tasks/tools.py)) comment on le trouve. Qui n'a pas construit
   l'image avec cette option voit la tâche sautée, et le reste tourne. L'outil est un logiciel libre,
   et rien ne s'installe sur l'ordinateur de la personne : le banc lui-même s'en tient à Python seul.
2. `localbench/tasks/<jeu>.py` : une fonction qui reçoit ce que l'agent a laissé (`Work` : les
   fichiers avant, les fichiers après, son dernier message) et rend des critères
   `(nom, réussi, détail)`, et sa ligne dans `CHECKS`.
   [tasks/fr_1.py](../../localbench/tasks/fr_1.py) en donne vingt-quatre exemples ;
   [tasks/tools.py](../../localbench/tasks/tools.py) et [checks.py](../../localbench/checks.py) lisent
   un tableau, un montant ou une date quelle que soit leur écriture. Demandez ce qui a été demandé, et
   acceptez toutes les bonnes façons de l'écrire.
3. Le nom de chaque critère, en français, dans la table `said` de `localbench/lang/fr.json`.
4. Des tests, dans `tests/test_office.py` : un bon résultat passe, ne rien faire échoue, et l'erreur
   que la tâche doit attraper échoue.
5. Donnez la tâche à un vrai modèle, une fois, et dites dans la demande de fusion quel modèle, s'il
   l'a réussie, et pourquoi quand il ne l'a pas réussie. Une tâche que tous les modèles réussissent,
   ou aucun, apprend peu.

### Un document de l'épreuve vision

`data/vision/<jeu>/cases.json` : l'image et son empreinte, la question, et les valeurs à trouver,
chacune avec son genre (`text`, `amount`, `number`, `date`, `day`, `month`, `time`). L'image est
fabriquée par vous à partir de données inventées : pas le scan d'un vrai papier.

## 4. Ajouter un moteur, un outil d'agent ou un bac à sable

Un fichier, un adaptateur, et les épreuves ne changent pas :
[architecture.md](architecture.md) dit comment. Un adaptateur de bac à sable est le seul endroit où
une erreur peut nuire à la personne qui lance le banc : dites dans la demande de fusion ce qu'il
garantit, ce qu'il ne garantit pas, et comment vous l'avez essayé.

## Avant d'envoyer une demande de fusion

- `python -m unittest` passe sur votre ordinateur, sans rien d'installé que Python 3.11 ou plus
  récent : les tests n'ont besoin ni d'un modèle, ni d'un conteneur, ni de l'outil d'une tâche. Ils
  tournent ensuite sous Windows, Linux et macOS pour chaque demande de fusion.
- La description dit ce que vous avez lancé, sur quel système, et ce que vous n'avez pas pu essayer.
- Un seul sujet par demande. `README.md` et `README.fr.md` changent ensemble quand un chiffre ou un
  comportement qu'ils énoncent change.
- Vos commits sont à votre nom. Si un outil d'IA a aidé, dites-le dans la description ; pas de ligne
  `Co-Authored-By` pour lui dans les commits.

Votre contribution est publiée sous la licence du projet ([MIT](../../LICENSE)).
