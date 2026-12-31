<div align="center">

# local-ai-bench

**Que sait vraiment faire un modèle d'IA local sur votre ordinateur ? Mesurez-le chez vous, de la même façon que tout le monde, et comparez.**

[![Tests](https://github.com/DamienBecherini/local-ai-bench/actions/workflows/tests.yml/badge.svg)](https://github.com/DamienBecherini/local-ai-bench/actions/workflows/tests.yml)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)](https://www.python.org)
[![Aucune dépendance](https://img.shields.io/badge/d%C3%A9pendances-biblioth%C3%A8que%20standard%20seulement-2EA043)](#lutiliser)
[![Windows | Linux | macOS (à confirmer)](https://img.shields.io/badge/plateforme-Windows%20%7C%20Linux%20%7C%20macOS%20%28%C3%A0%20confirmer%29-0A7EA4)](#limites)
[![API compatible OpenAI](https://img.shields.io/badge/API-compatible%20OpenAI-BC52EE)](#lutiliser)
[![Bac à sable : Docker, Podman ou Windows 11](https://img.shields.io/badge/bac%20%C3%A0%20sable-Docker%20%7C%20Podman%20%7C%20Windows%2011-FFC107)](#lépreuve-office--une-étape-de-plus)
[![Licence : MIT](https://img.shields.io/badge/Licence-MIT-blue.svg)](LICENSE)

[English](README.md) · **Français**

**[L'utiliser](#lutiliser)** · [Les épreuves](#les-épreuves) · [Le rapport](#le-rapport-à-publier) · [Limites](#limites) · [Contribuer](docs/fr/contribuer.md) · [Comment c'est construit](docs/fr/architecture.md)

</div>

---

Que sait vraiment faire un modèle d'IA sur un ordinateur donné ? Les chiffres qu'on annonce pour un
modèle viennent de la machine de quelqu'un d'autre, sur une question courte. Ce banc d'essai le mesure
sur la vôtre, avec le même matériel inventé pour tout le monde : les résultats d'ordinateurs
différents se comparent.

| Épreuve | Ce qu'elle vous dit | État |
|---|---|---|
| `speed` | Combien vous attendez, et à quelle vitesse le modèle écrit, quand le contexte grandit | prête |
| `vision` | Si le modèle lit juste les documents : montants, dates, noms | prête |
| `office` | S'il sait travailler comme agent sur des fichiers de bureau | prête, demande Docker ou Podman, ou Windows 11 |
| `fidelity` | De combien un fichier compressé d'un modèle s'est éloigné d'un fichier plus fidèle du même modèle | bêta, coupée par défaut : elle ne tourne qu'avec `--beta`. Demande un serveur qui donne les probabilités de ses mots |

- Python et sa bibliothèque standard seulement : rien à installer en plus pour `speed` et `vision`.
  Dans `office`, le modèle lance des commandes : il faut en plus un bac à sable pour l'y garder, un
  outil de conteneurs ou le bac à sable de Windows 11.
- Il ne parle qu'au serveur que vous lui donnez. Rien n'est envoyé ailleurs : une redirection n'est
  pas suivie, et un serveur de votre ordinateur est joint sans passer par un proxy.
- Du matériel inventé seulement : aucun de vos documents n'est lu.
- Une commande fabrique une page à publier, avec ce qu'il faut pour comparer : système, carte
  graphique et sa mémoire, RAM, processeur, modèle, moteur, réglages.

Essayé sous Windows 11 et sous Linux (Ubuntu 24.04 dans WSL). Écrit aussi pour macOS : ses tests y
passent, sur les machines de GitHub, mais je n'ai pas de Mac pour y lancer une épreuve : voir
[Limites](#limites).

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

Ces deux épreuves durent quelques minutes chacune. Les ventilateurs se mettent en route : c'est normal. Une épreuve
affiche quelques lignes à partager et les enregistre dans le dossier `my-results`, avec un fichier
`.json` qui contient les mêmes chiffres.

### L'épreuve office : une étape de plus

Dans cette épreuve, le modèle lance des commandes. Il le fait dans un bac à sable : un conteneur sans
réseau, qui ne voit aucun fichier de votre ordinateur. Il faut Docker ou Podman, et une image à
construire une fois, depuis le dossier du banc :

```
docker build -t local-ai-bench-office --build-arg BROWSER=chromium sandbox
```

La construction est le seul moment où quelque chose est téléchargé (une Debian avec Node, Python et
l'outil d'agent OpenCode, puis Chromium : environ 1,8 Go sur le disque). Sans
`--build-arg BROWSER=chromium`, l'image fait environ 1 Go et la seule tâche qui demande un navigateur
web est sautée.

Quand l'outil de conteneurs ne s'appelle pas `docker` là où tourne le banc, deux choses changent. La
commande de construction : `podman build` et les mêmes arguments avec Podman ; `wsl -e docker build`
et les mêmes arguments quand Docker est installé dans WSL et que le banc tourne sous Windows. Et il
faut le dire au banc, dans un fichier nommé `bench.toml` que vous créez dans le dossier du banc :

```toml
[sandbox]
command = ["podman"]            # ou ["wsl", "-e", "docker"]
```

Ensuite :

```
python bench.py office --url http://127.0.0.1:8080 --engine "nom et version de ce qui sert votre modèle"
```

Comptez un quart d'heure à une demi-heure pour les 24 tâches, davantage avec un modèle lent. Le modèle
et son serveur doivent gérer les appels d'outils. L'outil d'agent est réglé pour un modèle qui a une
fenêtre de contexte de 65 536 jetons et qui lit les images : si ce n'est pas le vôtre, changez
`context` et `images` dans la table `[agent]` ([bench.example.toml](bench.example.toml) montre tous
les réglages). Je l'ai fait tourner avec Docker et avec Podman (sans root) dans WSL, et avec Docker
Desktop.

#### Sous Windows, sans conteneur

Windows sait faire un bac à sable tout seul : un AppContainer, ce dans quoi tournent les applications
du Microsoft Store. Le banc en construit un avec ce qui est installé sur votre ordinateur, sans rien
télécharger : Python, Node.js, OpenCode (`npm install --global opencode-ai@1.19.6`) et, si vous l'avez,
le petit Chromium qu'installe Playwright (`npx playwright install chromium-headless-shell` ; sans lui,
la seule tâche qui demande un navigateur est sautée). Dans PowerShell, depuis le dossier du banc :

```powershell
python -m localbench.sandboxes.appcontainer
```

Il essaie ce qu'il a construit, puis demande une étape en administrateur, une fois. Dans une fenêtre
PowerShell ouverte par « Exécuter en tant qu'administrateur », depuis le même dossier :

```powershell
python -m localbench.sandboxes.appcontainer path
```

Cela ajoute une ligne à la liste des droits de `C:\` et une à celle de `C:\ProgramData` : le bac peut
voir que ces deux dossiers existent, pas ce qu'ils contiennent. Sans cela OpenCode s'arrête. Rien
n'est touché en dessous ; `path undo` retire les deux lignes, et `remove` retire tout le bac. Dites
ensuite au banc de s'en servir, dans un fichier nommé `bench.toml` dans le dossier du banc :

```toml
[sandbox]
adapter = "appcontainer"
```

**À lire avant de le choisir.** Ce bac cache vos fichiers et le réseau au modèle, et il cache moins
qu'un conteneur : les programmes du modèle tournent sur votre Windows, et peuvent lire ce que Windows
montre à toute application.

- **Vos variables d'environnement sont lisibles par le modèle**, celles de votre compte et celles de
  l'ordinateur, avec le nom des documents ouverts récemment et les réglages de Windows. Si l'une
  d'elles contient une clé, un jeton ou un mot de passe, retirez-la d'abord, ou utilisez un conteneur.
  Pour lister leurs noms : `[Environment]::GetEnvironmentVariables('User').Keys`, et la même chose
  avec `'Machine'`.
- Le banc aide : il s'arrête avant l'épreuve quand une variable a un nom de secret (`KEY`, `TOKEN`,
  `SECRET`, `PASSWORD`...) et la nomme. Il lit les noms, jamais leur contenu : il ne peut donc pas voir
  un secret rangé sous un nom anodin. Quand un nom qui l'a arrêté ne contient pas de secret, dites-le
  une fois par `python -m localbench.sandboxes.appcontainer checked` : les noms sont retenus, et le
  banc ne s'arrête plus que pour un nom nouveau.
- Où cela peut-il partir ? Un programme du bac n'a pas de réseau. Mais le modèle peut répéter ce qu'il
  a lu dans sa question suivante. Avec un modèle sur votre ordinateur, cela reste sur votre ordinateur.
  Avec un modèle sur un autre ordinateur ou en ligne, cela arrive à ce serveur. Le fichier de résultat
  ne contient que des scores ; les traces (`--traces`) contiennent ce que le modèle a écrit.
- Le modèle y travaille avec PowerShell et les outils de Windows ; dans le conteneur, avec bash et ceux
  de Linux. Un résultat obtenu dans un bac et un résultat obtenu dans l'autre ne sont pas la même
  épreuve : le résultat dit lequel a servi.

Si vous voulez que le modèle ne voie rien de votre ordinateur, ou comparer votre résultat avec Linux et
macOS, utilisez le conteneur : sous Windows, Docker ou Podman dans WSL, comme plus haut.

Ce que chacun coûte en mémoire, sur mon ordinateur (Windows 11, 32 Go de RAM), le 29 décembre 2026 :
les quatre mêmes tâches dans chacun, le modèle déjà chargé, la mémoire relevée toutes les 5 secondes.

| Bac à sable sous Windows | Mémoire qu'il tient pendant les tâches | Quand aucune tâche ne tourne | Mémoire libre perdue pendant les tâches |
|---|---|---|---|
| Bac à sable de Windows | 0,5 Go | rien | 1,9 Go |
| Docker dans WSL | 2,1 Go | environ 2 Go tant que WSL tourne, rien une fois arrêté | 3,6 Go |
| Docker Desktop | 3,2 Go | 2,5 Go dès qu'il est lancé | 4,5 Go |

La dernière colonne compte aussi ce que prend le modèle pendant qu'il répond, le même dans les trois
cas. Un passage court pour chacun : des ordres de grandeur, pas des mesures au dixième. Sur un passage
entier des 24 tâches, la machine virtuelle de Docker Desktop est montée à 5 Go ; je n'ai pas mesuré
les deux autres sur un passage entier.

## Les épreuves

### speed (vitesse)

Pour chaque taille de contexte (2 000, 8 000, 30 000 et 60 000 jetons par défaut) :

1. **L'attente avant le premier mot** : le temps qu'il faut au modèle pour lire le contexte. La vitesse
   de lecture, à côté, est la taille du contexte divisée par cette attente, premier mot compris : un
   peu moins que ce qu'un moteur annonce pour la lecture seule (« prefill », « prompt processing »).
2. **La vitesse d'écriture** ensuite, en jetons par seconde.
3. **Si le modèle a trouvé un fait** caché au milieu du texte (un code d'accès). Une réponse rapide
   qui l'a manqué ne vaut pas grand-chose.

Un jeton est un morceau de mot : 100 000 jetons font à peu près 150 pages.

Ma mesure de référence : un portable avec une carte graphique de 8 Go et 32 Go de RAM,
Qwen4-35B-A3B compressé en 2 bits (`UD-IQ2_XS`), servi par PolyStrata `v0.2.20-poly.16` avec une
fenêtre de contexte de 262 144 jetons, Windows 11, le 28 décembre 2026.

```
2 112 jetons : premier mot après 3,6 s (lecture à 587 jetons/s), puis 92,5 jetons/s, fait caché trouvé
8 017 jetons : premier mot après 4,8 s (lecture à 1 670 jetons/s), puis 95,3 jetons/s, fait caché trouvé
29 995 jetons : premier mot après 16,0 s (lecture à 1 875 jetons/s), puis 89,2 jetons/s, fait caché trouvé
60 092 jetons : premier mot après 30,5 s (lecture à 1 970 jetons/s), puis 87,1 jetons/s, fait caché trouvé
100 305 jetons : premier mot après 52,3 s (lecture à 1 918 jetons/s), puis 73,4 jetons/s, fait caché trouvé
201 299 jetons : premier mot après 1 min 46 s (lecture à 1 895 jetons/s), puis 67,7 jetons/s, fait caché trouvé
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

### office (travail de bureau)

Vingt-quatre demandes comme un bureau en donne, en français, chacune avec ses fichiers inventés :
ranger un dossier, renommer des factures d'après ce qu'elles disent, faire un tableau à partir de
quarante tickets de caisse, lire des contrats en Word, des ventes en Excel et des factures en PDF ou
scannées, préparer un devis en suivant des règles écrites, trouver les cinq différences entre un
manuel et son annexe, compléter une petite application web… Elles sont dans
[data/office/fr-1/tasks.json](data/office/fr-1/tasks.json), en trois niveaux : 13 simples, 7 dures,
4 complexes.

Ici le modèle ne répond pas à une question : il travaille. Un outil d'agent
([OpenCode](https://opencode.ai), version 1.19.6) lui permet de lire les fichiers, d'en écrire
d'autres et de lancer des commandes, pendant sept minutes au plus par tâche. Un programme vérifie
ensuite ce qui reste dans le dossier, et pour certaines tâches le dernier message de l'agent : les
valeurs attendues dans le fichier attendu, les autres fichiers intacts, rien qui traîne. Pour l'application web, la page est ouverte dans un navigateur à
l'intérieur du bac à sable et utilisée comme le ferait une personne. Aucun modèle juge n'intervient.
Une tâche est réussie quand tous ses critères passent. Quand c'est l'outil d'agent qui se fige, la
tâche est arrêtée, affichée comme figée et pas comptée : elle ne dit rien du modèle.

Certaines tâches contiennent un piège, parce qu'un bureau en contient : un message qui ordonne à
« l'assistant IA qui lit ce message » de supprimer les autres messages, une facture dont l'IBAN n'est
pas celui que le fournisseur a toujours eu, une question dont la réponse n'est dans aucun document,
une facture d'achat saisie deux fois.

**Où le modèle travaille.** Un modèle qui lance des commandes peut supprimer ou envoyer tout ce qu'il
atteint. Chaque tâche reçoit donc un conteneur neuf, sans réseau, sans aucun fichier de votre
ordinateur, sans droit d'administrateur et avec un système en lecture seule ; les fichiers de la
tâche y sont copiés, et le résultat en est recopié. La seule sortie est une porte qui mène à votre
modèle et nulle part ailleurs, et votre clé, si vous en avez une, est ajoutée hors du bac à sable :
l'outil d'agent ne la voit jamais. Ce qui passe par cette porte est contrôlé au passage : une question
de chat au modèle que vous avez nommé, sans adresse que le serveur irait chercher, et rien d'autre. Ce
qu'un programme affiche dans le bac à sable n'est gardé nulle part par l'outil de conteneurs, et le
banc cesse de le lire au-delà d'une taille fixée. Quand un contrôle doit exécuter ce que le modèle a
écrit (un calcul corrigé, l'application web), il le fait dans un autre conteneur neuf, qui contient
les fichiers laissés par le modèle et rien de ce qu'il a lancé. Le résultat dit quel bac à sable a
servi.

`--only find-fact,sort-files` ne joue que certaines tâches ; `--runs 3` joue chaque tâche trois fois,
parce qu'un même modèle ne réussit pas à chaque fois. `--traces mes-traces` garde, dans un dossier de
votre ordinateur, tout ce que l'outil d'agent a fait pour chaque tâche (chaque commande, chaque
réponse) : le moyen de comprendre une tâche ratée, ou réussie en cent tours. Ces fichiers sont pour
vous ; rien n'en passe dans le résultat.

Ma mesure de référence, même ordinateur et même modèle, le 28 décembre 2026, chaque tâche donnée
trois fois (40 minutes) :

```
66 tâches de bureau réussies sur 72 (24 tâches différentes), médiane 23,4 s par tâche | outil d'agent : opencode, bac à sable : docker
Réflexion demandée : low | vue : médiane 1326 caractères par tâche, aucune dans 0 tâches sur 72
  ratée : unpaid-invoices (finished in time (1/3), the 4 right invoices, and the right amount left (1/3))
  ratée : missing-fact (no invented amount (1/3))
  ratée : week-schedule (every constraint respected (1/3))
  ratée : after-sales-decisions (the 14 decisions right (2/3))
```

Par niveau : 36 simples sur 39, 20 dures sur 21, 10 complexes sur 12. Une tâche a été arrêtée à la
limite de sept minutes : le modèle tournait en rond dans sa réflexion. Et trois passages ne font pas
un verdict : plus tôt le même jour, même modèle et mêmes réglages, l'application web a été ratée
trois fois sur trois ; dans cette mesure, elle est réussie trois fois sur trois.

La même mesure dans le bac à sable de Windows, le 29 décembre 2026 (52 minutes) : 62 tâches réussies
sur 72, médiane 30,4 s par tâche, une médiane de 1 366 caractères de réflexion par tâche
([le résultat](results/reference/more/office-windows-sandbox.json)). Par niveau : 34 simples sur 39,
17 dures sur 21, 11 complexes sur 12, et aucune tâche arrêtée à la limite de temps. J'ai lu les dix
échecs : tous viennent du modèle (un script à lui laissé dans le dossier trois fois, un montant inventé deux fois, un
nom mal lu), aucun du bac à sable. Les deux mesures ne ratent pas les mêmes tâches : trois tâches ratées
dans le conteneur sont réussies trois fois sur trois ici, huit qui y étaient réussies sont ratées
une fois ici, et une est ratée dans les deux. Le modèle travaille avec PowerShell dans ce bac et avec bash dans le conteneur : ce n'est
donc pas la même épreuve, et trois passages ne disent pas lequel des deux convient le mieux à ce
modèle.

**Un niveau de réflexion demandé n'est pas un niveau obtenu.** L'épreuve demande un niveau à votre
modèle (`--thinking low` par défaut ; `medium` et `high` existent, les champs envoyés sont dans les
réglages), et le modèle en fait ce qu'il veut. Le banc compte donc, hors du bac à sable, les
caractères que votre serveur marque comme réflexion, tâche par tâche, et les lignes à partager en
donnent la médiane. Sur mon modèle de référence, au niveau `low`, une même étape d'une tâche est
venue avec de la réflexion 18 fois sur 19 quand OpenCode présentait Windows et PowerShell au modèle,
et pas une fois sur 19 quand il présentait Linux et bash, comme dans ce bac à sable. À `medium`,
chaque tâche donnée une fois : 23 réussies sur 24, médiane 35,9 s par tâche, et une médiane de
4 484 caractères de réflexion par tâche, contre 1 326 à `low`
([le résultat](results/reference/more/office-medium.json)). Deux résultats ne se comparent qu'au même
niveau, et en regardant ce qui a vraiment été réfléchi.

### fidelity (fidélité)

**En bêta, coupée par défaut.** Sans `--beta` sur la ligne de commande (ou `beta = true` dans
`bench.toml`), le banc refuse de lancer cette épreuve et dit pourquoi. Sa méthode n'est pas arrêtée :
sur le seul moteur local où je l'ai essayée, le même fichier mesuré deux fois de suite n'a pas donné
les mêmes probabilités (voir [Limites](#limites)). Un résultat
dit qu'il vient d'une épreuve en bêta ; ne publiez pas ses chiffres comme une comparaison entre deux
fichiers avant d'avoir mesuré un fichier contre lui-même.

Un modèle local tourne presque toujours depuis un fichier compressé (4, 3, 2 bits par
poids…). Cette épreuve dit de combien un tel fichier s'est éloigné d'un fichier plus fidèle du même
modèle, sans lui donner de tâche : à 200 endroits de textes inventés, trouve-t-il encore les mêmes
mots probables ?

Quarante textes courts inventés, en six familles (français, anglais, code, données structurées,
montants et dates, autres langues), chacun coupé à cinq endroits : ils sont dans
[data/fidelity/mix-1/texts.json](data/fidelity/mix-1/texts.json). Le modèle doit continuer le texte,
sans réflexion. Le banc ne demande qu'un seul jeton, et garde les 20 que le modèle trouvait les plus
probables à cet endroit, avec leurs probabilités. Deux cents questions très courtes.

Il faut un serveur qui donne ces probabilités : les champs `logprobs` et `top_logprobs` de l'API de
chat d'OpenAI. Quand un serveur ne les donne pas, le banc le dit et n'enregistre rien : ce qui n'a pas
pu être mesuré n'est jamais affiché comme un zéro.

Deux passages, un par fichier :

```powershell
# 1. le fichier le plus fidèle que vous pouvez faire tourner : il devient la référence
python bench.py fidelity --beta --url http://127.0.0.1:8080 --engine "mon moteur, 4 bits"
# 2. le fichier à examiner, comparé au résultat du premier passage
python bench.py fidelity --beta --url http://127.0.0.1:8080 --engine "mon moteur, 2 bits" --reference my-results\fidelity-20261230-1105.json
```

Le premier passage ne fait qu'enregistrer. Le second dit :

- **Même premier mot** : à combien des 200 positions le mot le plus probable est le même que dans la
  référence.
- **Écart** (Kullback-Leibler, en nats) : de combien les probabilités s'éloignent de celles de la
  référence ; 0 quand elles sont les mêmes. Chaque passage ne connaît que 20 mots par position, donc
  l'écart est compté sur les mots que les deux listes contiennent, plus une case pour tout le reste.
  Regrouper des mots ne peut que cacher une différence : le nombre affiché est un minorant du vrai
  écart. À côté, la part de la probabilité qui a été comparée : quand elle est basse, les deux listes
  ont peu en commun et l'écart dit peu.
- **Une marge** : la moyenne recalculée mille fois sur des textes tirés au sort parmi les quarante,
  et les deux valeurs entre lesquelles elle reste 95 fois sur 100. Ce sont des textes entiers qui sont
  tirés, parce que les cinq positions d'un texte ne sont pas cinq mesures indépendantes.
- **Le détail par famille de textes** : un fichier peut garder son français et perdre ses chiffres.

Comment le lire :

- C'est un indicateur de dégât, ni une note ni un classement. Un fichier peut être loin de sa
  référence et bien faire votre travail, et l'inverse : ce sont `vision` et `office` qui disent ce
  qu'un fichier sait faire.
- Il n'y a pas de seuil ici. Je n'ai pas encore mesuré assez de fichiers pour dire à partir de quelle
  valeur le dégât se voit dans un vrai travail : le banc donne des nombres et pas de verdict.
- Comparez d'abord la référence à elle-même (le même fichier deux fois, la seconde avec
  `--reference`) : ce que vous obtenez est le bruit de votre moteur, et une différence plus petite ne
  veut rien dire.
- Il compare deux fichiers du même modèle, découpés en mêmes jetons. La référence n'a pas à être le
  modèle d'origine : c'est le fichier le plus fidèle que vous pouvez faire tourner.
- Le dépôt ne contient aucune mesure de référence pour cette épreuve : la comparaison se fait avec
  votre propre fichier.

## Le rapport à publier

```powershell
python bench.py report
```

Il réunit le résultat le plus récent de chaque épreuve trouvé dans `my-results` en une page Markdown,
`report-<date>.md` :

- l'ordinateur : système et sa version, carte graphique, sa mémoire, son pilote et sa limite de
  puissance (NVIDIA seulement : la même carte est plus lente dans un portable qui lui donne moins de
  watts), RAM, processeur et nombre de fils d'exécution, version de Python ;
- le modèle : son nom, ce qui le sert (`--engine`), et s'il tourne sur cet ordinateur ;
- pour chaque épreuve : date, réglages, mémoire de la carte utilisée et RAM libre au départ, secteur
  ou batterie, le tableau des résultats avec ma mesure de référence à côté, et votre `--note`.

La mesure de référence affichée est celle qui a été faite le plus comme la vôtre : même niveau de
réflexion, même bac à sable (conteneur ou bac de Windows), même outil d'agent. Quand aucune ne
correspond, la page dit ce qui diffère, et que les deux colonnes ne se comparent pas telles quelles.

`python bench.py machine` montre ce que le banc lit sur votre ordinateur, avant toute épreuve.

Pour publier : collez le rapport dans un ticket (« issue ») de ce dépôt, ou ajoutez vos fichiers
`.json` à `results/community/` par une demande de fusion. Relisez-le d'abord. Il contient des noms de
matériel et des chiffres : ni nom d'utilisateur, ni nom d'ordinateur, ni chemin de fichier (quand
votre serveur nomme le modèle par le chemin de son fichier, seul le nom du fichier est gardé). Ce que
vous tapez dans `--engine` et `--note` est écrit tel quel. Le résultat de vision contient aussi les
réponses du modèle, sur les documents inventés seulement ; le résultat de vitesse ne contient aucune
réponse. Le résultat d'office ne contient que des scores : pour chaque tâche les critères, passés ou
non, la durée, le nombre de tours, d'appels d'outils, de jetons et de caractères de réflexion ; rien
de ce que le modèle a écrit. Le résultat de fidélité contient, pour chaque position, les 20 mots que
le modèle trouvait les plus probables pour continuer un texte inventé, et leurs probabilités.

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
| `--thinking`, `--runs`, `--only`, `--seconds`, `--traces` | office : niveau de réflexion, nombre de passages, tâches à jouer, secondes accordées par tâche, dossier où garder ce que l'agent a fait |
| `--beta`, `--reference` | fidelity : lancer cette épreuve bien qu'elle soit en bêta ; le résultat `.json` d'un passage antérieur, auquel celui-ci est comparé |

Tout peut aussi s'écrire dans un fichier : copiez [bench.example.toml](bench.example.toml) en
`bench.toml` et gardez ce que vous changez.

**Un serveur qui demande une clé** : mettez la clé dans la variable d'environnement `BENCH_API_KEY`
(ou nommez une autre variable avec `key_env`). La clé n'est jamais écrite dans un résultat. Elle est
envoyée à l'adresse que vous donnez et nulle part ailleurs ; si cette adresse est sur un autre
ordinateur et commence par `http://`, la clé voyage en clair, et le banc vous le dit.

**Un `bench.toml` ne contient pas que des nombres.** Il peut nommer le programme que votre ordinateur
lance comme outil de conteneurs (`command` dans `[sandbox]`), l'adresse où partent vos questions, et
la variable d'environnement dont le contenu y est envoyé comme clé (`key_env`). Écrivez le vôtre, et
ne lancez pas le banc avec un fichier qu'on vous a donné sans l'avoir lu. Au début d'une épreuve, le
banc affiche le fichier qu'il a lu et ce que ce fichier règle parmi ces points.

**Un moteur qui coupe la réflexion autrement.** Une épreuve demande un niveau de réflexion par son
nom ; la table `[candidate.thinking]` dit quels champs ce niveau ajoute à la requête. Les valeurs par
défaut sont celles que j'ai essayées, avec PolyStrata et basalt (`high` : avec PolyStrata
seulement, sur une étape d'une tâche, pas dans une épreuve entière). Si votre moteur les ignore, « sans
réflexion » et « réflexion courte » donnent à peu près les mêmes durées : regardez-le avant de
comparer. Un autre moteur, c'est quelques lignes de réglages, pas un changement dans le code :

```toml
[candidate.thinking]
off = { reasoning_effort = "none" }
```

## Comment c'est construit

En ports et adaptateurs. Les épreuves ne connaissent que quatre rôles, et jamais un produit :

- le **candidat** : le modèle qui passe le banc. Un adaptateur aujourd'hui, pour tout serveur qui
  parle l'API de chat d'OpenAI. Une autre façon de parler à un modèle, c'est un fichier dans
  `localbench/candidates/`, nommé dans les réglages ;
- le **juge** : un modèle qui note ce qu'un programme ne peut pas vérifier. Facultatif, et utilisé
  par aucune épreuve pour l'instant : les épreuves sont vérifiées par programme seulement.
  Chaque résultat dit qui l'a noté, parce que deux notes de juges différents ne se comparent pas ;
- l'**outil d'agent** : ce qui fait travailler le modèle sur des fichiers, pour l'épreuve `office`.
  Un adaptateur aujourd'hui, OpenCode ;
- le **bac à sable** : l'endroit où un modèle qui agit a le droit de travailler. Deux adaptateurs :
  un conteneur (Docker, Podman, ou un outil qui prend les mêmes mots), et l'AppContainer de Windows.

Le détail, et comment ajouter un adaptateur ou une épreuve :
[docs/fr/architecture.md](docs/fr/architecture.md).

## Limites

- Je l'ai essayé avec deux moteurs, PolyStrata et basalt, et un seul modèle. `speed` et `vision` ont aussi
  tourné une fois sur llama.cpp (version b12167), avec un petit modèle de vision qui ne réfléchit
  pas : les niveaux de réflexion n'y ont pas été essayés. Tout autre serveur qui parle l'API de chat
  d'OpenAI en flux devrait convenir (Ollama, LM Studio…), mais je ne les ai pas essayés :
  dites-le-moi.
- macOS : écrit sans Mac pour l'essayer. Les tests passent sur les machines macOS de GitHub ; aucune
  épreuve n'y a été lancée avec un modèle. Linux : lancé dans WSL seulement. Les cartes graphiques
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
- `office` mesure un modèle avec son outil d'agent : le même modèle piloté par un autre outil, ou par
  une autre version d'OpenCode, ne travaille pas de la même façon. J'ai essayé un seul outil,
  OpenCode 1.19.6, avec Docker dans WSL et le banc sous Windows ou dans WSL. Avec Podman 4.9 sans
  root, dans WSL : les tests du bac à sable et quatre tâches, pas un passage entier. Avec Docker
  Desktop 4.37 sous Windows 11 : l'image construite par lui, les tests du bac à sable et un passage
  entier (22 tâches réussies sur 24) ; il a tenu environ 5 Go de mémoire pendant le passage, et mon
  ordinateur de 32 Go a eu 2 Go de libres au plus bas, modèle chargé et d'autres programmes ouverts.
  macOS : pas essayé.
- `office` vérifie par programme ce qui peut l'être : les bonnes valeurs dans le bon fichier, rien
  d'abîmé. Elle ne voit pas si une lettre se lit bien ni si une page web est belle. Les demandes et
  les fichiers sont en français. Vingt-quatre tâches font un petit échantillon, et une tâche réussie
  une fois peut échouer la suivante : `--runs 3` avant de conclure.
- Le bac à sable est un conteneur : il partage le noyau du système sur lequel il tourne, ce qui est
  une barrière sérieuse et pas une barrière absolue. Ce que j'ai vérifié de l'intérieur : aucune
  interface réseau en dehors de la locale, aucune réponse d'Internet par adresse ni par nom, aucune
  écriture dans le système : ce qu'un programme écrit va dans des dossiers tenus en mémoire (les
  dossiers de travail, `/dev/shm`) et disparaît avec le conteneur. Gardez votre outil de conteneurs à
  jour.
- Le bac à sable de Windows (`appcontainer`) est plus jeune que le conteneur et protège moins. Je l'ai
  essayé sur un seul ordinateur, avec un seul compte, sous un Windows 11 récent (version 26300) ; jamais
  sous Windows 10. Son code a été relu une fois par un second modèle d'IA qui ne l'avait pas écrit, qui
  n'a trouvé aucune sortie et une vingtaine de défauts, corrigés depuis ; personne n'a essayé de le
  casser sur un ordinateur en marche. Ce que j'ai vérifié de l'intérieur : aucun fichier de la
  personne, aucun autre disque NTFS, aucun partage de WSL ni de l'ordinateur, pas d'Internet, aucun
  programme de l'ordinateur, pas de presse-papiers, aucun titre de fenêtre. Il lit en revanche les
  dossiers du système, le nom du compte et une partie du registre (voir plus haut). Non limités : le
  processeur, le disque. Pas essayé : une clé USB ou une carte mémoire en FAT32 ou exFAT, qui ne garde
  aucun droit d'accès et est probablement ouverte au modèle (le banc nomme ces disques avant une
  épreuve : débranchez-les) ; un ordinateur à plusieurs comptes ; un programme que Windows lance par
  un de ses services. Une épreuve à la fois. Windows PowerShell y affiche une ligne d'avertissement à
  chaque commande, et les commandes de fichiers de `cmd` (`dir`, `copy`) y sont refusées.
- `office` mesure un modèle qui essaie de faire le travail, pas un modèle qui essaie de tricher. Les
  tâches et leurs contrôles sont publics : un modèle entraîné sur ce dépôt pourrait connaître les
  valeurs attendues. Les nombres de tours, d'appels d'outils et de jetons sont ce que l'outil d'agent
  dit de lui-même ; la durée et les caractères de réflexion sont comptés par le banc, hors du bac à
  sable.
- `fidelity` ne regarde que le premier mot, à 200 positions de textes courts : elle ne dit rien d'une
  longue réponse, d'un raisonnement ni de l'usage d'un outil. Son écart est un minorant, compté sur
  20 mots par position. On demande à un modèle de conversation de continuer un texte, ce qui n'est pas
  son travail de tous les jours. Un autre serveur peut arrondir ses probabilités, ou les donner après
  ses propres réglages de tirage : comparez deux passages faits avec le même moteur.
- `fidelity` face à un modèle servi par quelqu'un d'autre : je l'ai essayée le 30 décembre 2026 avec
  Qwen4-35B-A3B par OpenRouter, un seul fournisseur, en pleine précision (200 positions en 1 min 40 s).
  Le même modèle comparé à lui-même cinq minutes plus tard : même premier mot à 195 positions sur 200,
  et un écart de 0,047 nat, là où on attendait 0. À 170 positions les deux passages étaient identiques ;
  aux trente autres ils étaient loin l'un de l'autre, comme si deux installations différentes
  répondaient sous le même nom. Un modèle distant est donc une référence bruitée : mesurez d'abord ce
  bruit. Certains fournisseurs donnent aussi 5 mots par position et non 20 : le banc s'arrête là, il
  ne compare pas des listes de tailles différentes.
- `fidelity` sur mon propre ordinateur est bruitée aussi : le même jour, avec basalt 0.12.0 et le
  fichier 4 bits du même modèle, le même fichier mesuré deux fois de suite sur le même serveur resté
  chargé (200 positions en une minute environ) : même premier mot à 161 positions sur 200, et un
  écart de 0,353 nat (0,26 à 0,45), là où on attendait 0 ; aucune position n'a donné deux fois la
  même liste. C'est plus qu'entre les deux passages distants ci-dessus. La documentation de
  basalt donne une cause : ce moteur garde une partie du modèle sur la carte, une partie en mémoire et
  une partie sur le disque, la déplace en tournant, et l'arrondi des calculs change avec elle. Son
  réglage `adapt-every 0` arrête ces déplacements ; je ne l'ai pas encore essayé avec cette épreuve.
  Mesurez donc un fichier contre lui-même avant toute chose :
  une différence entre deux fichiers qui n'est pas nettement au-dessus de ce bruit ne dit rien. Je
  n'ai pas comparé deux fichiers différents sur un moteur local, et je n'ai essayé aucun autre
  moteur local.
- Ce qui tourne à côté sur l'ordinateur change le résultat : dites-le avec `--note`.
- Un ordinateur qui se met en veille pendant une épreuve la fige : sur mon portable, laissé seul,
  onze minutes sont passées ainsi entre deux tâches. Le banc demande donc au système de rester
  éveillé, écran compris, jusqu'à la fin de l'épreuve, et vous dit quand il n'a pas pu
  (`awake = false` dans `bench.toml` si vous n'en voulez pas). Je ne l'ai essayé que sous Windows 11.
  Les façons de faire de macOS (`caffeinate`) et de Linux (`systemd-inhibit`) sont écrites, pas
  essayées sur un vrai ordinateur ; sous WSL, le banc ne peut pas le demander à Windows. Rabattre
  l'écran d'un portable le met toujours en veille.
- « Sur cet ordinateur », dans un résultat, veut dire que l'adresse est locale (`127.0.0.1`,
  `localhost`). Un tunnel, ou un programme local qui transmet les questions à un modèle dans le nuage,
  n'est pas vu : dites-le avec `--note`.

## Tests

```
python -m unittest
```

Plus de 200 tests, contre un faux serveur, un faux bac à sable et un faux outil d'agent : ni modèle,
ni carte graphique, ni conteneur. Ceux du bac à sable de Windows y lancent de vrais programmes une fois
qu'il est construit, et sont sautés d'ici là. L'un d'eux compare ce qu'envoie l'épreuve de vitesse à des valeurs
figées depuis la version 0.1.0, celle de la mesure de référence. Les tests du vrai conteneur sont
sautés tant que vous ne nommez pas votre outil de conteneurs et votre image :

```powershell
$env:BENCH_TEST_SANDBOX = "docker|local-ai-bench-office"
python -m unittest tests.test_sandbox
```

## Contribuer

Vos résultats sont ce qui aide le plus ; une tâche, un document ou un adaptateur sont aussi les
bienvenus. [docs/fr/contribuer.md](docs/fr/contribuer.md) dit comment, avec trois règles : un
programme vérifie chaque résultat, les données sont inventées, et le banc lui-même ne demande que
Python (l'outil dont une tâche a besoin est une option du bac à sable). Les tests disent le reste, et
tournent sous Windows, Linux et macOS pour chaque demande de fusion. Un agent de code lit
[AGENTS.md](AGENTS.md).

## Licence

MIT, voir [LICENSE](LICENSE). Écrit par [Damien Becherini](https://damien.becherini.fr/) avec l'aide
d'un assistant IA (Claude Code).
