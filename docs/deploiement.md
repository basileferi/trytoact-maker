# Déploiement sur un sous-domaine

## Serveur nécessaire

- Linux 64 bits (x86_64) avec Docker et Docker Compose
- **4 cœurs et 8 Go de RAM au minimum** : une conversion utilise environ 3 Go de RAM et
  tout le processeur pendant 1 à 3 minutes
- 15 Go de disque (image d'environ 6 Go avec les modèles, plus les fichiers en cours)
- Ports 80 et 443 ouverts

## 1. DNS

Crée un enregistrement `A` (et `AAAA` si tu as de l'IPv6) pour ton sous-domaine, par exemple
`doublage.mondomaine.fr`, qui pointe vers l'adresse IP du serveur.

## 2. Récupérer le projet

```bash
git clone https://github.com/basileferi/trytoact-maker.git
cd trytoact-maker
cp .env.example .env
```

Dans `.env`, remplace `doublage.example.com` par ton sous-domaine aux deux endroits
(`TTM_DOMAIN` et `TTM_PUBLIC_ORIGIN`), et ajuste les limites si besoin.

## 3. Construire et lancer

```bash
docker compose build        # long la première fois : torch et les modèles (~2 Go)
docker compose up -d
docker compose logs -f
```

Caddy obtient automatiquement un certificat HTTPS pour le sous-domaine.

## 4. Créer les comptes

```bash
docker compose exec app python -m trytoact_maker.web.users add alice
docker compose exec app python -m trytoact_maker.web.users list
docker compose exec app python -m trytoact_maker.web.users passwd alice
docker compose exec app python -m trytoact_maker.web.users remove alice
```

Supprimer un compte ou changer son mot de passe coupe immédiatement ses sessions.

## 5. Vérifier

- `https://doublage.mondomaine.fr` redirige vers la page de connexion.
- [securityheaders.com](https://securityheaders.com) et
  [SSL Labs](https://www.ssllabs.com/ssltest/) doivent donner la note A ou mieux.

## Mises à jour

```bash
git pull
docker compose build --pull
docker compose up -d
```

Les sessions en cours sont coupées au redémarrage ; les comptes sont conservés dans le
volume `app-data`.

## Si tu as déjà un serveur web (nginx…)

Supprime le service `proxy` de `compose.yaml`, publie l'application uniquement en local et
indique l'adresse de ton proxy :

```yaml
  app:
    ports:
      - "127.0.0.1:8000:8000"
    environment:
      TTM_TRUSTED_PROXIES: 10.253.53.1   # passerelle du réseau Docker vue par le conteneur
```

Puis inspire-toi de [`deploy/nginx.conf.example`](../deploy/nginx.conf.example).

## Sauvegarde

Seul le fichier des comptes mérite une sauvegarde :

```bash
docker compose cp app:/data/users.json ./users.json.bak
```
