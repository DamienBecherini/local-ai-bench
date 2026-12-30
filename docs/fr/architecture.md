*[English version](../architecture.md)*

# Comment local-ai-bench est construit

## Le patron : ports et adaptateurs

Une épreuve a besoin de choses extérieures : un modèle à interroger, un outil qui fait travailler un
modèle sur des fichiers, un endroit où cet outil ne peut rien abîmer, plus tard un modèle pour noter.
Si une épreuve nommait un produit
(« appelle llama.cpp comme ceci »), chaque nouveau moteur demanderait de modifier chaque épreuve, et
le code se remplirait de `if moteur == ...`.

Les épreuves ne connaissent donc que des **ports** : de courtes descriptions de ce dont elles ont
besoin, écrites dans [localbench/ports.py](../../localbench/ports.py) sans nommer aucun produit. Un
**adaptateur** traduit un port vers un outil réel. L'adaptateur se choisit par son nom dans les
réglages : ajouter un moteur, c'est ajouter un fichier, et les épreuves ne changent pas.

Ce qui diffère entre deux moteurs qui parlent le même protocole n'est pas du code non plus : ce sont
des données. La façon de dire à un serveur de ne pas réfléchir est une table des réglages
(`[candidate.thinking]`), et une épreuve demande seulement le niveau nommé `off`.

```
bench.py                     point d'entrée : python bench.py <épreuve | report | machine>
bench.example.toml           tous les réglages, avec leur valeur par défaut
localbench/
  ports.py                   Candidate, Sandbox, AgentTool, Judge : ce dont les épreuves ont besoin
  candidates/openai.py       adaptateur : tout serveur qui parle l'API de chat d'OpenAI
  sandboxes/docker.py        adaptateur : un conteneur sans réseau (Docker, Podman)
  sandboxes/appcontainer.py  adaptateur : l'AppContainer de Windows, pour un ordinateur sans outil de
                             conteneurs ; son en-tête dit ce qu'il garantit et ce qu'il ne garantit pas
  sandboxes/inside.py        le petit serveur copié dans un bac à sable : sa seule sortie
  sandboxes/taskkill.py      copié dans le bac à sable de Windows : arrête un programme sans WMI, qui y est refusé
  door.py                    l'autre bout de cette sortie, tenu par le banc
  silence.py                 distingue un outil d'agent figé d'un modèle lent
  agents/opencode.py         adaptateur : OpenCode
  trials/speed.py            une épreuve : ce qui est envoyé, ce qui est mesuré, comment c'est dit
  trials/vision.py
  trials/office.py
  trials/fidelity.py
  tasks/fr_1.py              à quoi ressemble un bon résultat pour chaque tâche du jeu fr-1
  tasks/drive_browser.py     copié dans un bac à sable : ouvre une page écrite par un modèle et joue un scénario
  checks.py                  vérifications par programme : montant, date, heure, texte…
  timing.py                  une question chronométrée, la même pour tous les adaptateurs
  machine.py                 ce qui est lu sur l'ordinateur, par système
  awake.py                   l'ordinateur tenu éveillé pendant une épreuve, une façon par système
  watts.py                    la limite de puissance de la carte, lue pendant qu'elle travaille
  config.py                  valeurs par défaut, puis bench.toml, puis la ligne de commande
  results.py                 le fichier de résultat, la même enveloppe pour toutes les épreuves
  report.py                  la page à publier
  lang/en.json, fr.json      les messages
data/vision/fr-1/            documents et valeurs attendues de l'épreuve de vision
data/office/fr-1/            demandes et fichiers de départ de l'épreuve de bureau
data/fidelity/mix-1/         textes de l'épreuve de fidélité
sandbox/Dockerfile           l'image du bac à sable, à construire sur votre ordinateur
results/reference/           les mesures de référence affichées à côté des vôtres dans le rapport
tests/
```

Le code, ses noms et ses commentaires sont en anglais.

## Les quatre ports

**Candidat** (`Candidate`) : le modèle qui passe le banc. `model_name()`, `describe()` (ce qui va
dans le résultat : jamais une clé), `cautions()` (ce que la personne doit savoir avant l'épreuve : une
clé qui va voyager en clair) et `stream(request)`, qui rend la réponse morceau par morceau.
L'adaptateur ne chronomètre rien : c'est `timing.py` qui le fait, pour que tous les moteurs soient
mesurés de la même façon. `forward(...)` transmet une question écrite par un outil d'agent, et y
ajoute ce qui doit rester hors du bac à sable : la clé, et la façon de dire à ce serveur de réfléchir ;
`thought()` dit combien de réflexion les réponses transmises ont portée. `next_word(request, most)`
donne ce que le modèle trouve le plus probable comme premier mot de sa réponse, avec les
probabilités, pour l'épreuve de fidélité ; une liste vide quand le serveur ne le dit pas.

**Bac à sable** (`Sandbox`) : l'endroit où un modèle qui agit a le droit de travailler. `open()` donne
un dossier de travail neuf et vide ; les fichiers y sont copiés puis relus en mémoire, une commande
s'y lance avec un délai, et `door(answer)` ouvre la seule sortie. `describe()` dit ce que le bac à
sable garantit, et va dans le résultat : deux bacs à sable ne protègent pas de la même façon.

**Outil d'agent** (`AgentTool`) : le programme qui laisse le modèle lire, écrire et lancer des
commandes jusqu'à ce qu'il dise avoir fini (OpenCode, par exemple). `work(box, prompt, model_url,
model, seconds)` tape une demande à l'outil dans un bac à sable et rend son dernier message, le nombre
de fois où il a interrogé le modèle, et s'il a fini à temps. `patience(answer)` dit combien de temps
l'outil peut rester sans rien demander au modèle après une réponse : au-delà, l'outil ou le bac à sable
est figé (`silence.py`). La tâche est arrêtée, marquée `frozen` dans le résultat, et ne compte ni comme
réussie ni comme ratée.

**Juge** (`Judge`) : un modèle qui note ce qu'un programme ne peut pas vérifier. Le port est écrit,
aucun adaptateur encore, et aucune épreuve ne s'en sert : tout ce que donnent les épreuves est vérifié
ou calculé par programme, ce qui est gratuit, reproductible et comparable d'une personne à l'autre.
Quand une épreuve aura besoin d'un juge, le résultat dira lequel a noté, dans son champ `judge` :
deux notes de juges différents ne se comparent pas.

## Un modèle qui agit : l'épreuve de bureau

Dans l'épreuve `office`, le modèle lance des commandes. Rien de ce qu'il écrit n'est tenu pour sûr :
chaque tâche reçoit un bac à sable neuf, jeté ensuite.

```
 votre ordinateur                       │  bac à sable : ni réseau, ni fichier à vous
                                        │
 le modèle  ◄── candidat ◄── door.py ◄──┼── inside.py ◄── outil d'agent ──► les fichiers de la tâche
 (et sa clé)                            │   (127.0.0.1)
```

- Les fichiers de la tâche sont copiés par le tube d'une commande, et ce que l'agent a laissé est
  relu de la même façon, en mémoire. Rien n'est partagé entre l'ordinateur et le bac à sable : ni
  dossier, ni port.
- Le bac à sable n'a aucun réseau. L'outil d'agent parle à un petit serveur sur son propre `127.0.0.1`
  ([sandboxes/inside.py](../../localbench/sandboxes/inside.py)), qui écrit chaque question sur sa
  sortie standard. Le banc la lit ([door.py](../../localbench/door.py)) et la donne au candidat, et à
  rien d'autre. La clé est ajoutée là : elle n'entre jamais dans le bac à sable.
- Tout ce qui sort du bac à sable a été écrit par des programmes que le modèle commande, et se lit
  comme tel. La porte prend des messages de taille bornée et sert quelques requêtes à la fois ; le
  candidat laisse passer la liste des modèles et une question de chat, réécrite avec son propre nom
  de modèle et refusée quand elle nomme une adresse à aller chercher. Ce qu'une commande affiche et
  les fichiers qu'elle laisse sont lus jusqu'à une taille fixée. Un nom de fichier, un événement de
  l'outil d'agent ou un texte construit pour coûter des minutes à un contrôle font échouer la tâche,
  jamais l'épreuve.
- Un programme contrôle ensuite ce qui reste ([tasks/](../../localbench/tasks/)) : quels fichiers
  existent, ce qu'ils contiennent, ce que l'agent a dit. Les contrôles qui doivent exécuter quelque
  chose d'écrit par le modèle l'exécutent eux aussi dans un bac à sable, et dans un neuf, qui contient
  les fichiers laissés par l'agent et rien de ce qu'il a lancé : un calcul corrigé avec node,
  une application web dans un navigateur sans écran, piloté par
  [tasks/drive_browser.py](../../localbench/tasks/drive_browser.py) par le tube de débogage du
  navigateur, avec la bibliothèque standard seulement.
- Une tâche dit ce qu'elle demande au bac à sable en plus de python3 et de node
  (`"needs": ["browser"]`). L'épreuve regarde une fois ce que le bac à sable contient ; une tâche dont
  le besoin n'est pas couvert est sautée, le banc le dit et le résultat la cite. Le navigateur est une
  option de l'image (`--build-arg BROWSER=chromium`).
- Le résultat ne contient que des scores : le nom de chaque critère et s'il est passé. Aucun fichier
  et aucun message du modèle n'est enregistré.

Un jeu de tâches, ce sont des données et des contrôles : `data/office/<jeu>/tasks.json` contient les
demandes et les fichiers de départ, `localbench/tasks/<jeu>.py` dit à quoi ressemble un bon résultat.

## Ajouter un adaptateur de candidat

1. Créez `localbench/candidates/<nom>.py` avec une fonction `create(settings)` qui rend un objet doté
   des méthodes de `Candidate`. `settings` est la table `[candidate]` des réglages.
2. Traduisez une `Request` (texte, images, maximum de jetons, température, niveau de réflexion) en un
   appel à votre outil, et rendez un `Chunk` pour chaque morceau reçu : son texte, si c'était de la
   réflexion, et les comptes de jetons quand l'outil les donne.
3. Utilisez-le : `adapter = "<nom>"` dans `bench.toml`.

[candidates/openai.py](../../localbench/candidates/openai.py) fait moins de deux cent cinquante lignes
et peut servir de modèle. Un bac à sable ou un outil d'agent s'ajoute de la même façon : un fichier dans
`localbench/sandboxes/` ou `localbench/agents/`, nommé dans la table `[sandbox]` ou `[agent]`.

## Ajouter une épreuve

Un fichier dans `localbench/trials/` ; son nom devient une commande. Il expose `DEFAULTS`,
`arguments`, `settings_from`, `run`, `lines` et `table` : voir le début de
[trials/\_\_init\_\_.py](../../localbench/trials/__init__.py). Les réglages vont dans `[<épreuve>]` de
`bench.toml`, les messages dans `lang/*.json`, le matériel dans `data/<épreuve>/`.

Une épreuve dont la méthode n'est pas arrêtée écrit `BETA = True` dans son fichier, comme `fidelity`.
Elle ne tourne alors que si la personne le demande (`--beta`, ou `beta = true` dans `bench.toml`),
et son résultat comme le rapport disent que c'est une épreuve en bêta. Rien d'autre ne change : aucun
test sur le nom d'une épreuve.

## Le fichier de résultat

La même enveloppe pour toutes les épreuves ; une épreuve où le modèle agit ajoute `sandbox` et `agent` :

```json
{
 "bench": {"name": "local-ai-bench", "version": "0.2.0", "trial": "vision", "date": "2026-12-28", "time": "11:04"},
 "machine": {"system": "Windows", "system_version": "11 (10.0.26300)", "architecture": "AMD64",
             "gpu": [{"name": "...", "vram_gb": 8, "vram_used_mb": 6360, "driver": "610.88", "source": "nvidia-smi",
                      "power_limit_w": 50, "power_max_w": 65}],
             "ram_gb": 32, "ram_available_gb": 8.2, "cpu": "...", "cpu_threads": 16, "power": "mains", "python": "3.12.10"},
 "candidate": {"adapter": "openai", "model": "...", "place": "local", "engine": "..."},
 "judge": null,
 "note": "",
 "settings": {"data": "fr-1", "thinking": ["off", "low"], "runs": 3, "temperature": 0},
 "complete": true,
 "results": [{"id": "invoice", "thinking": "off", "run": 1, "expected": 4, "found": 4, "missing": [], "seconds": 9.9}]
}
```

`machine` est lu juste avant le début de l'épreuve : `vram_used_mb` et `ram_available_gb` disent ce
qui était pris à ce moment-là, modèle compris quand il est déjà chargé. `power_limit_w`
fait exception : la limite en vigueur sur une carte NVIDIA est lue pendant l'épreuve (`watts.py`),
quand la carte travaille, parce qu'un portable en annonce une plus haute au repos. `power_max_w` est la
plus haute que la carte accepte. Les deux sont absentes quand la carte n'a jamais travaillé, ou quand le
pilote ne les donne pas. `place` vaut `local` pour une
adresse sur l'ordinateur lui-même, `remote` sinon ; l'adresse n'est pas écrite.

## Ce que fait une vérification

`checks.py` cherche une valeur attendue dans une réponse. Chaque genre de valeur a une fonction,
inscrite dans la table `CHECKERS` ; un fichier de données nomme le genre. Un montant se compare comme
un nombre : `2 415,29`, `2,415.29` et `2415.29` sont le même ; une date se compare comme une date,
quelle que soit son écriture ; un texte se compare sans la casse, les accents ni le gras de Markdown.
Une vérification dit si la bonne valeur est là. Elle ne voit pas une valeur fausse écrite à côté.
