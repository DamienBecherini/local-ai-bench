# Comment local-ai-bench est construit

*English: [../architecture.md](../architecture.md)*

## Le patron : ports et adaptateurs

Une épreuve a besoin de choses extérieures : un modèle à interroger, plus tard un modèle pour noter
et un outil qui fait travailler un modèle sur des fichiers. Si une épreuve nommait un produit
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
  ports.py                   Candidate, Judge : ce dont les épreuves ont besoin
  candidates/openai.py       adaptateur : tout serveur qui parle l'API de chat d'OpenAI
  trials/speed.py            une épreuve : ce qui est envoyé, ce qui est mesuré, comment c'est dit
  trials/vision.py
  checks.py                  vérifications par programme : montant, date, heure, texte…
  timing.py                  une question chronométrée, la même pour tous les adaptateurs
  machine.py                 ce qui est lu sur l'ordinateur, par système
  config.py                  valeurs par défaut, puis bench.toml, puis la ligne de commande
  results.py                 le fichier de résultat, la même enveloppe pour toutes les épreuves
  report.py                  la page à publier
  lang/en.json, fr.json      les messages
data/vision/fr-1/            documents et valeurs attendues de l'épreuve de vision
results/reference/           les mesures de référence affichées à côté des vôtres dans le rapport
tests/
```

Le code, ses noms et ses commentaires sont en anglais.

## Les trois ports

**Candidat** (`Candidate`) : le modèle qui passe le banc. `model_name()`, `describe()` (ce qui va
dans le résultat : jamais une clé) et `stream(request)`, qui rend la réponse morceau par morceau.
L'adaptateur ne chronomètre rien : c'est `timing.py` qui le fait, pour que tous les moteurs soient
mesurés de la même façon.

**Juge** (`Judge`) : un modèle qui note ce qu'un programme ne peut pas vérifier. Le port est écrit,
aucun adaptateur encore, et aucune épreuve ne s'en sert : tout ce que donnent `speed` et `vision` est
vérifié par programme, ce qui est gratuit, reproductible et comparable d'une personne à l'autre.
Quand une épreuve aura besoin d'un juge, le résultat dira lequel a noté, dans son champ `judge` :
deux notes de juges différents ne se comparent pas.

**Outil d'agent** : ce qui fait travailler le modèle sur des fichiers (OpenCode, par exemple), pour
l'épreuve `office`. Pas encore écrit.

## Ajouter un adaptateur de candidat

1. Créez `localbench/candidates/<nom>.py` avec une fonction `create(settings)` qui rend un objet doté
   des trois méthodes de `Candidate`. `settings` est la table `[candidate]` des réglages.
2. Traduisez une `Request` (texte, images, maximum de jetons, température, niveau de réflexion) en un
   appel à votre outil, et rendez un `Chunk` pour chaque morceau reçu : son texte, si c'était de la
   réflexion, et les comptes de jetons quand l'outil les donne.
3. Utilisez-le : `adapter = "<nom>"` dans `bench.toml`.

[candidates/openai.py](../../localbench/candidates/openai.py) fait environ quatre-vingt-dix lignes et
peut servir de modèle.

## Ajouter une épreuve

Un fichier dans `localbench/trials/` ; son nom devient une commande. Il expose `DEFAULTS`,
`arguments`, `settings_from`, `run`, `lines` et `table` : voir le début de
[trials/\_\_init\_\_.py](../../localbench/trials/__init__.py). Les réglages vont dans `[<épreuve>]` de
`bench.toml`, les messages dans `lang/*.json`, le matériel dans `data/<épreuve>/`.

## Le fichier de résultat

La même enveloppe pour toutes les épreuves :

```json
{
 "bench": {"name": "local-ai-bench", "version": "0.2.0", "trial": "vision", "date": "2026-12-28", "time": "11:04"},
 "machine": {"system": "Windows", "system_version": "11 (10.0.26300)", "architecture": "AMD64",
             "gpu": [{"name": "...", "vram_gb": 8, "vram_used_mb": 6360, "driver": "610.88", "source": "nvidia-smi"}],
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
qui était pris à ce moment-là, modèle compris quand il est déjà chargé. `place` vaut `local` pour une
adresse sur l'ordinateur lui-même, `remote` sinon ; l'adresse n'est pas écrite.

## Ce que fait une vérification

`checks.py` cherche une valeur attendue dans une réponse. Chaque genre de valeur a une fonction,
inscrite dans la table `CHECKERS` ; un fichier de données nomme le genre. Un montant se compare comme
un nombre : `2 415,29`, `2,415.29` et `2415.29` sont le même ; une date se compare comme une date,
quelle que soit son écriture ; un texte se compare sans la casse, les accents ni le gras de Markdown.
Une vérification dit si la bonne valeur est là. Elle ne voit pas une valeur fausse écrite à côté.
