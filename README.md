# TryToAct Maker

[![CI](https://github.com/basileferi/trytoact-maker/actions/workflows/ci.yml/badge.svg?branch=develop)](https://github.com/basileferi/trytoact-maker/actions/workflows/ci.yml)
[![CodeQL](https://github.com/basileferi/trytoact-maker/actions/workflows/codeql.yml/badge.svg?branch=develop)](https://github.com/basileferi/trytoact-maker/actions/workflows/codeql.yml)
[![Licence : Apache 2.0](https://img.shields.io/badge/licence-Apache%202.0-blue.svg)](LICENSE)

Crée automatiquement un pack de doublage `.trytoact` pour [TryToAct](https://trytoact.com)
à partir d'une vidéo (`.mp4`, `.mov`, `.mkv`, `.webm`) ou d'un lien YouTube : piste de fond
sans les voix, répliques transcrites et minutées, personnages regroupés par voix.

Deux façons de l'utiliser :

- **Version web privée** à héberger sur ton serveur, avec des comptes créés par toi.
- **Ligne de commande** sur ton ordinateur.

> La version 1 (interface Gradio locale) reste disponible avec le tag
> [`v1.0.0`](https://github.com/basileferi/trytoact-maker/tree/v1.0.0).

## Version web (Docker)

```bash
cp .env.example .env          # renseigne ton sous-domaine
docker compose up -d --build
docker compose exec app python -m trytoact_maker.web.users add <nom>
```

Guide complet : [docs/deploiement.md](docs/deploiement.md).

## En local

Prérequis : Linux, `python3`, `ffmpeg`, et Node.js (ou Deno) pour les liens YouTube.
Le premier lancement installe tout dans `.venv/` (environ 3 Go avec les modèles).

```bash
./run.sh ma-video.mp4                          # crée sorties/ma-video.trytoact
./run.sh "https://www.youtube.com/watch?v=…"   # depuis YouTube
./run.sh ma-video.mov --personnages 2 --langue fr

./run.sh users add moi                         # version web en local :
./run.sh serve                                 # http://127.0.0.1:8000
```

## Fonctionnement

1. **Vidéo** : vérification du format, puis conversion en MP4 H.264/AAC si nécessaire.
2. **Piste de fond** : [Demucs](https://github.com/facebookresearch/demucs) sépare les voix
   du reste (musique, bruitages).
3. **Répliques** : [faster-whisper](https://github.com/SYSTRAN/faster-whisper) transcrit les
   voix isolées mot par mot ; les répliques sont découpées aux fins de phrase et aux silences.
4. **Personnages** : empreinte vocale [ECAPA](https://huggingface.co/speechbrain/spkrec-ecapa-voxceleb)
   de chaque réplique, puis regroupement par voix (4 personnages au maximum).
5. **Pack** : `video.mp4`, `karaoke.mp3` et `pack.json` réunis dans un zip `.trytoact`.

<details>
<summary>Format de <code>pack.json</code></summary>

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
</details>

## Limites

- Les personnages sont reconnus **à la voix** : un acteur qui joue plusieurs rôles est vu
  comme un seul personnage. Les rôles se corrigent dans le Studio TryToAct après import.
- La transcription peut contenir des erreurs : relis les sous-titres dans le Studio.
- Calcul sur processeur : environ 1 minute de calcul par minute de vidéo.
- N'utilise que des vidéos que tu as le droit d'exploiter.

## Sécurité

La version web est conçue pour être exposée sur Internet : comptes Argon2id, sessions
côté serveur, protection CSRF, CSP stricte, validation de tous les fichiers et liens,
conversions isolées, conteneur non root en lecture seule, dépendances figées avec empreintes.
Détails : [docs/securite.md](docs/securite.md). Pour signaler une faille : [SECURITY.md](SECURITY.md).

## Contribuer

Voir [CONTRIBUTING.md](CONTRIBUTING.md) et le [code de conduite](CODE_OF_CONDUCT.md).

## Licence

[Apache 2.0](LICENSE) © 2026 basileferi.

Projet indépendant, non affilié à TryToAct.
