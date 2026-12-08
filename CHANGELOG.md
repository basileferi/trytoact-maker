# Changelog

Toutes les évolutions notables de ce projet sont consignées ici.

Le format suit [Keep a Changelog](https://keepachangelog.com/fr/1.1.0/) et le projet
respecte le [versionnage sémantique](https://semver.org/lang/fr/).

## [Non publié]

### Ajouté

- Version web privée : API FastAPI et page HTML/JS sans dépendance.
- Comptes créés par l'administrateur (`trytoact-maker-users`), mots de passe Argon2id.
- Sessions côté serveur, protection CSRF, en-têtes de sécurité, CSP stricte.
- File d'attente des conversions, exécutées dans des processus isolés avec délai maximal.
- Déploiement Docker : image non root en lecture seule, reverse proxy Caddy en HTTPS.
- Dépendances figées avec empreintes (`requirements.lock`).
- Tests automatisés, CI GitHub Actions, CodeQL, Dependabot, analyse Trivy.
- Licence Apache 2.0, politique de sécurité, guide de contribution, code de conduite.

### Modifié

- Le code est organisé en paquet Python (`src/trytoact_maker`).
- Les vidéos reçues sont vérifiées (format, durée, piste audio) avant tout traitement, et
  ffmpeg ne lit que des fichiers locaux.
- Les liens sont limités à YouTube et reconstruits à partir de l'identifiant de la vidéo.

### Supprimé

- L'interface Gradio (toujours disponible dans la version 1.0.0).

## [1.0.0] - 2026-12-09

### Ajouté

- Création d'un pack `.trytoact` à partir d'une vidéo ou d'un lien YouTube.
- Interface locale Gradio et ligne de commande.

[Non publié]: https://github.com/basileferi/trytoact-maker/compare/v1.0.0...develop
[1.0.0]: https://github.com/basileferi/trytoact-maker/releases/tag/v1.0.0
