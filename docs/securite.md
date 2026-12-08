# Sécurité : modèle de menace et protections

Ce document décrit ce que la version web protège, contre quoi, et comment. Aucune
application n'est infaillible : l'objectif est de réduire la surface d'attaque au minimum
et de limiter l'impact de toute faille éventuelle (défense en profondeur).

## Ce qu'on protège

| Bien | Pourquoi |
|------|----------|
| Le serveur | Il ne doit pas devenir une porte d'entrée vers le reste du site ou du réseau. |
| Les comptes | Personne ne doit pouvoir lancer de conversion sans y avoir été invité. |
| Les fichiers des utilisateurs | Une vidéo ou un pack ne doit être accessible qu'à son auteur. |
| Les ressources (CPU, RAM, disque) | Une conversion est coûteuse : pas d'abus ni de saturation. |

## Attaquants envisagés

1. **Un inconnu sur Internet** sans compte, qui cherche à entrer ou à saturer le serveur.
2. **Un utilisateur connecté malveillant**, qui envoie des fichiers ou des liens piégés, ou
   tente d'accéder aux fichiers des autres.
3. **Un site tiers** qui tente de faire agir le navigateur d'un utilisateur connecté (CSRF,
   clickjacking).
4. **Une dépendance compromise** (attaque de la chaîne d'approvisionnement).

## Protections

### Accès

- Pas d'inscription : les comptes sont créés par l'administrateur (`trytoact-maker-users`).
- Mots de passe de 12 caractères minimum, hachés avec **Argon2id** (RFC 9106).
- Vérification en temps quasi constant, même pour un compte inexistant (pas d'énumération
  des comptes), avec un message d'erreur identique dans tous les cas.
- Blocage après 5 échecs par compte et 20 par adresse IP sur 15 minutes.
- Le nombre de vérifications simultanées est limité (chaque vérification Argon2 coûte 64 Mio).

### Sessions

- Jeton aléatoire de 256 bits, stocké **haché** côté serveur ; le cookie ne contient rien d'autre.
- Cookie `__Host-` avec `Secure`, `HttpOnly`, `SameSite=Strict`, `Path=/`, sans `Domain`.
- Expiration après 2 h d'inactivité et 12 h au maximum ; 10 sessions par compte au plus.
- Un compte supprimé ou un mot de passe changé coupe immédiatement toutes ses sessions.
- Nouveau jeton à chaque connexion (pas de fixation de session).

### Requêtes

- **CSRF** : toute requête qui modifie quelque chose doit porter un en-tête `Origin` égal à
  l'origine publique configurée, en plus de `SameSite=Strict`.
- **Host** : seuls les noms d'hôte configurés sont acceptés (pas d'empoisonnement d'en-tête Host).
- **Taille** : les corps de requête sont plafonnés avant et pendant leur lecture (413), et
  limités à 16 Kio hors envoi de vidéo. Le reverse proxy applique la même limite.
- Pas de documentation d'API exposée (`/docs`, `/openapi.json` désactivés).
- Erreurs génériques côté client ; le détail reste dans les journaux du serveur.

### Navigateur

- **CSP stricte** : `default-src 'none'`, scripts et styles uniquement depuis le site, aucun
  script en ligne, aucune ressource externe.
- Le texte venant du serveur est inséré avec `textContent`, jamais `innerHTML` (pas de XSS).
- `X-Frame-Options: DENY` et `frame-ancestors 'none'` (pas de clickjacking), `nosniff`,
  `Referrer-Policy: no-referrer`, `Permissions-Policy`, COOP/CORP, HSTS.

### Fichiers envoyés

- Le nom du fichier envoyé n'est **jamais** utilisé comme chemin : la vidéo est enregistrée
  sous un nom fixe dans un dossier au nom aléatoire.
- `ffprobe`/`ffmpeg` ne peuvent lire que des fichiers locaux (`-protocol_whitelist file`) :
  une « vidéo » qui est en fait une playlist pointant vers `file:///etc/passwd` ou vers une
  adresse interne est refusée.
- Le conteneur est vérifié (MP4/MOV, MKV/WebM uniquement) et le démultiplexeur est imposé ;
  durée maximale et présence d'une piste audio contrôlées avant tout traitement lourd.
- Les métadonnées sont supprimées de la vidéo du pack.

### Liens YouTube

- Liste blanche stricte : seuls `youtube.com`, `m.youtube.com`, `music.youtube.com` et
  `youtu.be`, en HTTPS, sans identifiants ni port.
- Seul l'identifiant de la vidéo (11 caractères) est extrait ; l'URL transmise à yt-dlp est
  **reconstruite** par l'application (pas de SSRF, pas d'injection d'options).
- yt-dlp est limité à l'extracteur YouTube, sans playlist ni direct, avec durée et taille
  maximales.

### Conversions

- Une conversion à la fois par utilisateur, file d'attente bornée, nombre de travailleurs
  configurable.
- Chaque conversion s'exécute dans un **processus séparé**, avec un environnement réduit, un
  dossier temporaire dédié et un délai maximal (le processus est tué au-delà).
- Les arguments sont construits par l'application (`--option=valeur`, puis `--`) : un titre
  ou un nom de fichier ne peut pas être interprété comme une option.
- Un utilisateur ne peut consulter ou télécharger que ses propres conversions (un travail
  appartenant à quelqu'un d'autre répond « introuvable »). Les identifiants sont aléatoires
  (128 bits) et validés.
- La vidéo source est supprimée dès la fin de la conversion ; le pack l'est après 1 h, et
  tout est effacé au redémarrage.

### Conteneur et déploiement

- Image minimale, utilisateur non root (UID 10001), système de fichiers en **lecture seule**,
  toutes les capacités Linux retirées, `no-new-privileges`, limites de mémoire, de CPU et de
  processus.
- L'application n'est pas exposée directement : seul le reverse proxy (HTTPS automatique)
  publie des ports. Seul ce proxy est autorisé à transmettre l'adresse IP du client.
- Les modèles sont intégrés à l'image : à l'exécution, le seul accès sortant utile est YouTube.

### Chaîne d'approvisionnement

- Dépendances Python figées **avec empreintes SHA-256** (`requirements.lock`, `--require-hashes`).
- Images de base et actions GitHub épinglées par empreinte.
- CI : lint (règles de sécurité Bandit via Ruff), tests, `pip-audit`, analyse de l'image
  avec Trivy, analyse du code avec CodeQL ; mises à jour proposées par Dependabot.

## Limites connues

- Les sessions et compteurs de tentatives sont en mémoire : un redémarrage déconnecte tout le
  monde et remet les compteurs à zéro.
- `ffmpeg` décode des fichiers non fiables : c'est la surface d'attaque principale restante.
  Elle est contenue par le conteneur (lecture seule, non root, sans capacités) ; garde l'image
  à jour.
- Télécharger des vidéos depuis YouTube peut aller à l'encontre de ses conditions
  d'utilisation, et YouTube bloque souvent les adresses IP des hébergeurs. Le paramètre
  `TTM_ALLOW_YOUTUBE=0` désactive cette option.
- Pas de protection contre un déni de service volumétrique : c'est le rôle de l'hébergeur ou
  d'un service comme Cloudflare.
