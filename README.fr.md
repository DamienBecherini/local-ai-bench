# local-ai-bench

*English: [README.md](README.md)*

Que sait vraiment faire un modèle d'IA sur un ordinateur donné ? Les chiffres qu'on annonce pour un
modèle viennent de la machine de quelqu'un d'autre, sur une question courte. Ce banc d'essai le mesure
sur la vôtre, avec le même matériel inventé pour tout le monde : les résultats d'ordinateurs
différents se comparent.

| Épreuve | Ce qu'elle vous dit | État |
|---|---|---|
| `speed` | Combien vous attendez, et à quelle vitesse le modèle écrit, quand le contexte grandit | prête |
| `vision` | Si le modèle lit juste les documents : montants, dates, noms | prête |
| `office` | S'il sait travailler comme agent sur des fichiers de bureau | pas encore publiée |

- Python et sa bibliothèque standard seulement : rien à installer en plus.
- Il ne parle qu'au serveur que vous lui donnez. Rien n'est envoyé ailleurs : une redirection n'est
  pas suivie, et un serveur de votre ordinateur est joint sans passer par un proxy.
- Du matériel inventé seulement : aucun de vos documents n'est lu.
- Une commande fabrique une page à publier, avec ce qu'il faut pour comparer : système, carte
  graphique et sa mémoire, RAM, processeur, modèle, moteur, réglages.

Essayé sous Windows 11 et sous Linux (Ubuntu 24.04 dans WSL). Écrit aussi pour macOS, où je n'ai pas
pu l'essayer : voir [Limites](#limites).

## L'utiliser

Il faut Python 3.11 ou plus récent (essayé avec la version 3.12) et un modèle déjà démarré derrière
une adresse compatible OpenAI, par exemple `http://127.0.0.1:8080`.

### Avec votre assistant IA

Donnez-lui le texte de [docs/fr/texte-pour-votre-ia.txt](docs/fr/texte-pour-votre-ia.txt). Il
vérifie votre ordinateur, télécharge le banc, le lance et vous montre le rapport, en demandant votre
accord avant chaque téléchargement.

### À la main

Windows, dans PowerShell :

```powershell
cd $HOME\Documents
Invoke-WebRequest https://github.com/DamienBecherini/local-ai-bench/archive/refs/heads/main.zip -OutFile local-ai-bench.zip -UseBasicParsing
Expand-Archive local-ai-bench.zip -DestinationPath . -Force
cd local-ai-bench-main
python bench.py speed --url http://127.0.0.1:8080 --engine "nom et version de ce qui sert votre modèle"
python bench.py vision --url http://127.0.0.1:8080 --engine "nom et version de ce qui sert votre modèle"
python bench.py report
```

Linux ou macOS :

```bash
cd ~
curl -L -o local-ai-bench.zip https://github.com/DamienBecherini/local-ai-bench/archive/refs/heads/main.zip
python3 -m zipfile -e local-ai-bench.zip .
cd local-ai-bench-main
python3 bench.py speed --url http://127.0.0.1:8080 --engine "nom et version de ce qui sert votre modèle"
python3 bench.py vision --url http://127.0.0.1:8080 --engine "nom et version de ce qui sert votre modèle"
python3 bench.py report
```

Chaque épreuve dure quelques minutes. Les ventilateurs se mettent en route : c'est normal. Une épreuve
affiche quelques lignes à partager et les enregistre dans le dossier `my-results`, avec un fichier
`.json` qui contient les mêmes chiffres.

## Les épreuves

### speed (vitesse)

Pour chaque taille de contexte (2 000, 8 000, 30 000 et 60 000 jetons par défaut) :

1. **L'attente avant le premier mot** : le temps qu'il faut au modèle pour lire le contexte.
2. **La vitesse d'écriture** ensuite, en jetons par seconde.
3. **Si le modèle a trouvé un fait** caché au milieu du texte (un code d'accès). Une réponse rapide
   qui l'a manqué ne vaut pas grand-chose.

Un jeton est un morceau de mot : 100 000 jetons font à peu près 150 pages.

Ma mesure de référence : un portable avec une carte graphique de 8 Go et 32 Go de RAM,
Qwen4-35B-A3B compressé en 2 bits (`UD-IQ2_XS`), servi par PolyStrata `v0.2.20-poly.16` avec une
fenêtre de contexte de 262 144 jetons, Windows 11, le 28 décembre 2026.

```
2 112 jetons : premier mot après 3,6 s, puis 92,5 jetons/s, fait caché trouvé
8 017 jetons : premier mot après 4,8 s, puis 95,3 jetons/s, fait caché trouvé
29 995 jetons : premier mot après 16,0 s, puis 89,2 jetons/s, fait caché trouvé
60 092 jetons : premier mot après 30,5 s, puis 87,1 jetons/s, fait caché trouvé
100 305 jetons : premier mot après 52,3 s, puis 73,4 jetons/s, fait caché trouvé
201 299 jetons : premier mot après 1 min 46 s, puis 67,7 jetons/s, fait caché trouvé
```

Sur cette machine, l'attente grandit régulièrement, d'environ 50 secondes pour 100 000 jetons. Ce que
ça donne avec 12, 16 ou 24 Go de mémoire graphique, c'est la question pour laquelle ce banc existe :
je n'ai que 8 Go.

L'essai long, pour un modèle démarré avec une fenêtre de contexte de plus de 200 000 jetons :

```powershell
python bench.py speed --url http://127.0.0.1:8080 --steps 100000,200000 --pause 20
```

Il dure plusieurs minutes et fait chauffer l'ordinateur : `--pause 20` laisse 20 secondes de repos
entre deux tailles. Si une taille dépasse la fenêtre de contexte du serveur, l'essai s'arrête là et
garde ce qui a été mesuré. Certains serveurs raccourcissent le texte au lieu de le refuser : le banc
voit que le serveur a compté bien moins de jetons qu'il n'en a reçu, le dit, et ne garde pas cette
taille.

Comment elle mesure :

- **Le même texte pour tout le monde.** Des notes de réunion inventées, fabriquées à partir d'une
  graine fixe. Le texte et les questions sont en anglais, quelle que soit la langue des messages.
- **La taille s'ajuste à votre modèle.** Une première question courte compte combien de caractères
  font un jeton pour ce modèle, et le met en route. Le nombre affiché est celui que donne le serveur.
- **Le modèle ne peut pas réutiliser une lecture précédente.** Chaque question commence par une ligne
  unique, pour qu'un cache de préfixe ne masque pas le temps de lecture.
- **Les temps sont pris par le banc**, de la même façon pour tous les moteurs : l'attente est le
  délai avant le premier morceau de réponse, la vitesse est le nombre de jetons écrits ensuite divisé
  par le temps qu'ils ont pris. La réponse est limitée à 300 jetons.
- **La réflexion est coupée**, pour que l'attente soit la lecture du contexte et non une réflexion de
  longueur variable. La façon de le dire à votre moteur est un réglage : voir [Réglages](#réglages).

### vision (lecture de documents)

Dix documents de bureau inventés, en français, sous forme d'images : une facture, une facture dont
l'addition est fausse, un relevé de compte, un courrier, le même courrier photographié de travers au
téléphone, une note dans une police manuscrite, un graphique en barres, une liste de 28 dépenses à
additionner, un tableau de valeurs à comparer à des valeurs de référence, et la première facture
encore, petite et floue. Ils sont dans [data/vision/fr-1/](data/vision/fr-1/).

Le modèle reçoit une image et une question, en français. Un programme cherche ensuite chaque valeur
attendue dans sa réponse : 32 valeurs en tout, écrites dans
[cases.json](data/vision/fr-1/cases.json). Un montant est trouvé qu'il soit écrit `2 415,29` ou
`2,415.29`, une date qu'elle soit écrite `14 novembre 2026` ou `14/11/2026`. Aucun modèle juge
n'intervient : deux résultats se comparent.

Chaque document est montré une fois sans réflexion et une fois avec une réflexion courte. `--runs 3`
les montre trois fois : la facture floue n'est pas lue de la même façon à chaque fois.

Ma mesure de référence, même ordinateur et même modèle, le 28 décembre 2026, chaque document montré
trois fois :

```
Sans réflexion : 83 valeurs lues sur 96, 19 documents sur 30 entièrement justes, 4,5 s par document (médiane)
  manqué dans letter : 19 janvier (3/3), carnet (1/3), 45 € (1/3)
  manqué dans expenses-28-lines : 2 415,29 (3/3)
  manqué dans invoice-blurry : 573,36 € (3/3)
  manqué dans invoice-wrong-sum : 212 € (1/3)
  manqué dans letter-phone-photo : 45 € (1/3)
Réflexion courte : 94 valeurs lues sur 96, 28 documents sur 30 entièrement justes, 7,2 s par document (médiane)
  manqué dans invoice-blurry : 573,36 € (1/3)
  manqué dans letter-phone-photo : carnet (1/3)
```

Une valeur fausse est donnée avec la même assurance qu'une juste : sur la facture floue, le modèle a
écrit 573,58 € là où la facture dit 573,36 €.

## Le rapport à publier

```powershell
python bench.py report
```

Il réunit le résultat le plus récent de chaque épreuve trouvé dans `my-results` en une page Markdown,
`report-<date>.md` :

- l'ordinateur : système et sa version, carte graphique, sa mémoire et son pilote, RAM, processeur et
  nombre de fils d'exécution, version de Python ;
- le modèle : son nom, ce qui le sert (`--engine`), et s'il tourne sur cet ordinateur ;
- pour chaque épreuve : date, réglages, mémoire de la carte utilisée et RAM libre au départ, secteur
  ou batterie, le tableau des résultats avec ma mesure de référence à côté, et votre `--note`.

`python bench.py machine` montre ce que le banc lit sur votre ordinateur, avant toute épreuve.

Pour publier : collez le rapport dans un ticket (« issue ») de ce dépôt, ou ajoutez vos fichiers
`.json` à `results/community/` par une demande de fusion. Relisez-le d'abord. Il contient des noms de
matériel et des chiffres : ni nom d'utilisateur, ni nom d'ordinateur, ni chemin de fichier (quand
votre serveur nomme le modèle par le chemin de son fichier, seul le nom du fichier est gardé). Ce que
vous tapez dans `--engine` et `--note` est écrit tel quel. Le résultat de vision contient aussi les
réponses du modèle, sur les documents inventés seulement ; le résultat de vitesse ne contient aucune
réponse.

## Réglages

| Option | Rôle |
|---|---|
| `--url` | Adresse du serveur. Par défaut `http://127.0.0.1:8080` |
| `--model` | Nom du modèle, quand le serveur en propose plusieurs. Par défaut : le premier de sa liste |
| `--engine` | Ce qui sert le modèle, pour votre résultat : `"llama.cpp b6123, context 65536"` |
| `--gpu` | Nom de votre carte graphique, quand elle n'est pas trouvée ou qu'elle est fausse |
| `--note` | Une courte remarque ajoutée au résultat : « navigateur ouvert »… |
| `--lang` | Langue des messages : `en` ou `fr`. Par défaut : celle de votre système |
| `--output` | Dossier des fichiers de résultat. Par défaut `my-results` |
| `--config` | Fichier de réglages. Par défaut : `bench.toml` du dossier courant, s'il existe |
| `--steps`, `--pause` | speed : tailles de contexte en jetons, et secondes de repos entre deux tailles |
| `--thinking`, `--runs`, `--only` | vision : niveaux de réflexion, nombre de passages, documents à montrer |

Tout peut aussi s'écrire dans un fichier : copiez [bench.example.toml](bench.example.toml) en
`bench.toml` et gardez ce que vous changez.

**Un serveur qui demande une clé** : mettez la clé dans la variable d'environnement `BENCH_API_KEY`
(ou nommez une autre variable avec `key_env`). La clé n'est jamais écrite dans un résultat. Elle est
envoyée à l'adresse que vous donnez et nulle part ailleurs ; si cette adresse est sur un autre
ordinateur et commence par `http://`, la clé voyage en clair, et le banc vous le dit. Un `bench.toml`
dit où part votre clé : écrivez le vôtre, ne lancez pas le banc avec celui qu'on vous a donné.

**Un moteur qui coupe la réflexion autrement.** Une épreuve demande un niveau de réflexion par son
nom ; la table `[candidate.thinking]` dit quels champs ce niveau ajoute à la requête. Les valeurs par
défaut sont celles que j'ai essayées, avec PolyStrata seulement. Si votre moteur les ignore, « sans
réflexion » et « réflexion courte » donnent à peu près les mêmes durées : regardez-le avant de
comparer. Un autre moteur, c'est quelques lignes de réglages, pas un changement dans le code :

```toml
[candidate.thinking]
off = { reasoning_effort = "none" }
```

## Comment c'est construit

En ports et adaptateurs. Les épreuves ne connaissent que trois rôles, et jamais un produit :

- le **candidat** : le modèle qui passe le banc. Un adaptateur aujourd'hui, pour tout serveur qui
  parle l'API de chat d'OpenAI. Une autre façon de parler à un modèle, c'est un fichier dans
  `localbench/candidates/`, nommé dans les réglages ;
- le **juge** : un modèle qui note ce qu'un programme ne peut pas vérifier. Facultatif, et utilisé
  par aucune épreuve pour l'instant : `speed` et `vision` sont vérifiées par programme seulement.
  Chaque résultat dit qui l'a noté, parce que deux notes de juges différents ne se comparent pas ;
- l'**outil d'agent** : ce qui fait travailler le modèle sur des fichiers, pour l'épreuve `office` à
  venir.

Le détail, et comment ajouter un adaptateur ou une épreuve :
[docs/fr/architecture.md](docs/fr/architecture.md).

## Limites

- Je l'ai essayé avec un seul moteur, PolyStrata, et un seul modèle. Tout serveur qui parle l'API de
  chat d'OpenAI en flux devrait convenir (llama.cpp, Ollama, LM Studio…), mais je ne les ai pas
  essayés : dites-le-moi.
- macOS : écrit sans Mac pour l'essayer. Linux : lancé dans WSL seulement. Les cartes graphiques
  autres que NVIDIA sont lues dans le système (registre de Windows, `/sys` sous Linux,
  `system_profiler` sous macOS) et je n'ai pu en essayer aucune : vérifiez avec
  `python bench.py machine`, et donnez le nom avec `--gpu` s'il est faux. Un Mac à puce Apple n'a pas
  de mémoire graphique séparée.
- Les vitesses varient d'un essai à l'autre. Sur mon portable, le même jour, la vitesse d'écriture à
  8 000 jetons est allée de 69 à 95 jetons par seconde, et à 60 000 jetons elle était de 87, puis de
  64 juste après sept minutes d'une autre épreuve. Les attentes n'ont pas bougé de plus de
  1,5 seconde. Lancez une épreuve deux fois avant de conclure, avec un repos entre deux épreuves.
- `speed` mesure la vitesse, pas la qualité des réponses. Le fait caché montre seulement que le
  modèle a bien lu le milieu du texte.
- `vision` dit si la bonne valeur est dans la réponse, et rien de plus. Elle ne voit pas une valeur
  fausse écrite à côté, ni une bonne valeur donnée à contresens : une réponse qui nomme le mois le
  plus haut comme le plus bas, ou qui cite toutes les lignes d'un tableau sans choisir, compte quand
  même. J'ai relu les réponses de ma mesure de référence sur ces documents : elles sont justes.
  Relisez les vôtres, elles sont dans le fichier `.json`. Elle ne dit rien non plus de la mise en
  page ni du style. Les documents sont des rendus nets et deux
  copies dégradées, pas de vrais scans ; l'écriture manuscrite est une police. Dix documents font un
  petit échantillon.
- Les documents et les questions de `vision` sont en français. Un modèle moins bon en français part
  avec un handicap qui n'a rien à voir avec ses yeux.
- Ce qui tourne à côté sur l'ordinateur change le résultat : dites-le avec `--note`.
- « Sur cet ordinateur », dans un résultat, veut dire que l'adresse est locale (`127.0.0.1`,
  `localhost`). Un tunnel, ou un programme local qui transmet les questions à un modèle dans le nuage,
  n'est pas vu : dites-le avec `--note`.

## Tests

```
python -m unittest
```

Plus de 50 tests, contre un faux serveur : ni modèle ni carte graphique. L'un d'eux compare ce
qu'envoie l'épreuve de vitesse à des valeurs figées depuis la version 0.1.0, celle de la mesure de
référence.

## Licence

MIT, voir [LICENSE](LICENSE). Écrit par [Damien Becherini](https://damien.becherini.fr/) avec l'aide
d'un assistant IA (Claude Code).
