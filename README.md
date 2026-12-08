# TryToAct Maker

Crée automatiquement un pack de doublage `.trytoact` pour [TryToAct](https://trytoact.com)
à partir d'une vidéo (`.mp4`, `.mov`, `.mkv`, `.webm`) ou d'un lien YouTube.

## Prérequis

- Linux avec `python3` et `ffmpeg`
- Node.js (ou Deno) pour les liens YouTube
- Environ 3 Go d'espace disque (dépendances et modèles)

Au premier lancement, `run.sh` crée un environnement Python dans `.venv/` (via
[uv](https://github.com/astral-sh/uv)) et installe les dépendances. Les modèles sont
téléchargés à la première utilisation.

## Utilisation

Interface dans le navigateur :

```bash
./run.sh
```

Dépose une vidéo ou colle un lien, choisis éventuellement le nombre de personnages et la
langue, puis clique sur **Créer le .trytoact**.

En ligne de commande :

```bash
./run.sh ma-video.mp4
./run.sh "https://www.youtube.com/watch?v=…"
./run.sh ma-video.mov --personnages 2 --langue fr
```

Les packs sont enregistrés dans `sorties/`. Pour les jouer, dépose le fichier sur
trytoact.com ou ouvre-le dans le Studio (Mode Créateur).

## Fonctionnement

1. **Vidéo** : téléchargement avec yt-dlp si besoin, puis conversion en MP4 H.264/AAC
   si la vidéo n'est pas déjà compatible avec les navigateurs.
2. **Piste de fond** : Demucs sépare les voix du reste (musique, bruitages). La piste
   sans voix devient la piste karaoké du pack.
3. **Répliques** : Whisper transcrit les voix isolées, mot par mot. Les répliques sont
   découpées aux fins de phrase et aux silences.
4. **Personnages** : chaque réplique reçoit une empreinte vocale (ECAPA), puis les
   répliques sont regroupées par voix, en 4 personnages au maximum.
5. **Pack** : `video.mp4`, `karaoke.mp3` et `pack.json` sont rassemblés dans un zip
   `.trytoact`.

### Format de `pack.json`

```json
{
  "title": "Titre du pack",
  "author": "",
  "characterNames": ["Personnage A", "Personnage B"],
  "clips": [
    { "start": 0.0, "end": 1.22, "character": "Personnage A", "caption": "Qu'est-ce qu'on fait ?" }
  ]
}
```

Les temps sont en secondes.

## Limites

- Les personnages sont reconnus **à la voix** : un acteur qui joue plusieurs rôles sera
  vu comme un seul personnage, et des répliques criées peuvent être mal attribuées.
  Les noms et l'attribution se corrigent dans le Studio TryToAct après import.
- La transcription peut contenir des erreurs : relis les sous-titres dans le Studio.
- Tout tourne sur le processeur : compte environ 3 minutes pour une vidéo de 2 min 30.
- N'utilise que des vidéos que tu as le droit d'exploiter.
