# context-ramp

*English: [README.md](README.md)*

À quelle vitesse répond une IA locale quand on lui donne un long document ? La vitesse qu'on annonce
pour un modèle est mesurée sur une question courte. Avec un long contexte, deux choses changent : on
attend avant le premier mot, et le modèle écrit ensuite moins vite.

`ramp.py` mesure les deux sur votre propre ordinateur, avec le même texte inventé pour tout le
monde : les résultats de machines différentes se comparent.

- Un seul fichier Python, sans rien à installer en plus.
- Il ne parle qu'au serveur local que vous lui donnez. Rien n'est envoyé ailleurs.
- Le résultat tient en quelques lignes à partager : le nom de votre matériel et les chiffres.

## Ce qu'il mesure

Pour chaque taille de contexte (2 000, 8 000, 30 000 et 60 000 jetons par défaut) :

1. **L'attente avant le premier mot** : le temps qu'il faut au modèle pour lire le contexte.
2. **La vitesse d'écriture** ensuite, en jetons par seconde.
3. **Si le modèle a trouvé un fait** caché au milieu du texte (un code d'accès). Une réponse rapide
   qui l'a manqué ne vaut pas grand-chose.

Un jeton est un morceau de mot : 100 000 jetons font à peu près 150 pages.

## Exemple

```
context-ramp 0.1.0, 2026-12-28
Carte : NVIDIA GeForce RTX 5070 Laptop GPU 8 Go | RAM : 32 Go | Processeur : Intel(R) Core(TM) Ultra 9 285H
Modèle : qwen4-35b-a3b-ud-iq2_xs
2 112 jetons : premier mot après 3,6 s, puis 92,5 jetons/s, fait caché trouvé
8 017 jetons : premier mot après 4,8 s, puis 95,3 jetons/s, fait caché trouvé
29 995 jetons : premier mot après 16,0 s, puis 89,2 jetons/s, fait caché trouvé
60 092 jetons : premier mot après 30,5 s, puis 87,1 jetons/s, fait caché trouvé
100 305 jetons : premier mot après 52,3 s, puis 73,4 jetons/s, fait caché trouvé
201 299 jetons : premier mot après 1 min 46 s, puis 67,7 jetons/s, fait caché trouvé
```

C'est ma mesure de référence : un portable avec une carte graphique de 8 Go et 32 Go de RAM,
Qwen4-35B-A3B compressé en 2 bits (`UD-IQ2_XS`), servi par PolyStrata `v0.2.20-poly.16` avec une
fenêtre de contexte de 262 144 jetons, Windows 11, le 28 décembre 2026. Fichier brut :
[results/](results/).

Sur cette machine, l'attente grandit régulièrement, d'environ 50 secondes pour 100 000 jetons, et la
vitesse d'écriture baisse d'environ un quart entre une question courte et 200 000 jetons. Ce que ça
donne avec 12, 16 ou 24 Go de mémoire graphique, c'est la question pour laquelle cet outil existe :
je n'ai que 8 Go.

## L'utiliser

Il faut Python 3.9 ou plus récent (essayé avec la version 3.12) et un modèle local déjà démarré
derrière une adresse compatible OpenAI, par exemple `http://127.0.0.1:8080`.

### Avec votre assistant IA

Donnez-lui le texte de [docs/fr/texte-pour-votre-ia.txt](docs/fr/texte-pour-votre-ia.txt). Il
vérifie votre ordinateur, télécharge le script, le lance et vous montre les lignes à partager, en
demandant votre accord avant chaque téléchargement.

### À la main

Windows, dans PowerShell :

```powershell
mkdir $HOME\Documents\context-ramp
cd $HOME\Documents\context-ramp
Invoke-WebRequest https://raw.githubusercontent.com/DamienBecherini/context-ramp/main/ramp.py -OutFile ramp.py
python ramp.py --url http://127.0.0.1:8080
```

Linux ou macOS :

```bash
mkdir -p ~/context-ramp && cd ~/context-ramp
curl -O https://raw.githubusercontent.com/DamienBecherini/context-ramp/main/ramp.py
python3 ramp.py --url http://127.0.0.1:8080
```

L'essai par défaut dure entre une et deux minutes sur mon portable. Les ventilateurs se mettent en
route : c'est normal. Les lignes à partager s'affichent à la fin et sont enregistrées dans un fichier
`ramp-<date>.txt`, avec un fichier `.json` qui contient les mêmes chiffres.

### L'essai long

```powershell
python ramp.py --url http://127.0.0.1:8080 --steps 100000,200000 --pause 20
```

Il demande un modèle démarré avec une fenêtre de contexte de plus de 200 000 jetons (avec
PolyStrata, j'utilise `--max-context 262144`), dure plusieurs minutes et fait chauffer l'ordinateur :
`--pause 20` laisse 20 secondes de repos entre deux tailles. Si une taille dépasse la fenêtre de
contexte du serveur, l'essai s'arrête là et garde ce qui a été mesuré.

### Options

| Option | Rôle |
|---|---|
| `--url` | Adresse du serveur local. Par défaut `http://127.0.0.1:8080` |
| `--model` | Nom du modèle, quand le serveur en propose plusieurs. Par défaut : le premier de sa liste |
| `--steps` | Tailles de contexte à essayer, en jetons, séparées par des virgules. Par défaut `2000,8000,30000,60000` |
| `--pause` | Secondes de repos entre deux tailles |
| `--gpu` | Nom de votre carte graphique, quand elle n'est pas trouvée (le script ne connaît que `nvidia-smi`) |
| `--note` | Une courte remarque ajoutée au résultat : « sur batterie », « navigateur ouvert »… |
| `--lang` | Langue des messages : `en` ou `fr`. Par défaut : celle de votre système |
| `--output` | Dossier des fichiers de résultat. Par défaut : le dossier courant |

Un serveur qui demande une clé : mettez-la dans la variable d'environnement `RAMP_API_KEY`. Elle
n'est jamais écrite dans le résultat.

## Comment il mesure

- **Le même texte pour tout le monde.** Des notes de réunion inventées, que le script fabrique à
  partir d'une graine fixe : rien à télécharger, et aucun de vos documents n'est lu. Le texte et les
  questions sont en anglais, quelle que soit la langue des messages.
- **La taille s'ajuste à votre modèle.** Une première question courte compte combien de caractères
  font un jeton pour ce modèle, et le met en route. Les tailles tombent ensuite à 5 % environ
  de la cible. Le nombre affiché est celui que donne le serveur.
- **Le modèle ne peut pas réutiliser une lecture précédente.** Chaque question commence par une ligne
  unique, pour qu'un cache de préfixe ne masque pas le temps de lecture.
- **Les temps sont pris par le script**, de la même façon pour tous les moteurs : l'attente est le
  délai avant le premier morceau de réponse, la vitesse est le nombre de jetons écrits ensuite divisé
  par le temps qu'ils ont pris. La réponse est limitée à 300 jetons.
- **La réflexion est coupée** là où le moteur connaît le réglage `enable_thinking`, pour que l'attente
  soit la lecture du contexte et non une réflexion de longueur variable. Les autres moteurs
  l'ignorent.

## Limites

- Je l'ai essayé avec un seul moteur, PolyStrata. Tout serveur qui parle l'API de chat d'OpenAI en
  flux devrait convenir (llama.cpp, Ollama, LM Studio…), mais je ne les ai pas essayés : dites-le-moi.
- Une seule question par taille. Les vitesses varient d'un essai à l'autre, surtout sur la plus
  petite taille : j'ai vu 76 puis 92 jetons par seconde à 2 000 jetons. Lancez-le deux fois avant de
  conclure.
- Il mesure la vitesse, pas la qualité des réponses. Le fait caché montre seulement que le modèle a
  bien lu le milieu du texte.
- Les cartes graphiques ne sont détectées que par `nvidia-smi`. Pour une autre marque : `--gpu`.
- Ce qui tourne à côté sur l'ordinateur change le résultat : dites-le avec `--note`.

## Partager votre résultat

Collez les lignes dans un ticket (« issue ») de ce dépôt, ou ajoutez le fichier `.json` au dossier
`results/` par une demande de fusion. Le résultat contient le nom de votre carte graphique et de
votre processeur, la quantité de RAM, le nom du modèle et les chiffres : ni nom d'utilisateur, ni
chemin de fichier, ni réponse du modèle.

## Tests

```
python -m unittest discover -s tests
```

Ils tournent contre un faux serveur : ni modèle ni carte graphique.

## Licence

MIT, voir [LICENSE](LICENSE). Écrit par [Damien Becherini](https://damien.becherini.fr/) avec l'aide
d'un assistant IA (Claude Code).
