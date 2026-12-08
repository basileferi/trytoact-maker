# Politique de sécurité

## Versions prises en charge

| Version | Prise en charge |
|---------|-----------------|
| `develop` (2.x en cours) | ✅ |
| 1.x (appli locale)       | ❌ (corrigée uniquement en cas de faille critique) |

## Signaler une vulnérabilité

**N'ouvre pas de ticket public pour une faille de sécurité.**

Utilise le signalement privé de GitHub :
[Signaler une vulnérabilité](https://github.com/basileferi/trytoact-maker/security/advisories/new).

Merci d'indiquer :

- la version ou le commit concerné ;
- les étapes pour reproduire le problème ;
- l'impact estimé (ce qu'un attaquant peut obtenir).

Tu recevras un accusé de réception sous 7 jours. Une correction est publiée dès que possible,
puis la faille est rendue publique avec un crédit pour toi si tu le souhaites.

## Périmètre

Sont concernés : le code de ce dépôt, l'image Docker construite à partir du `Dockerfile` et la
configuration fournie dans `compose.yaml` et `deploy/`.

Ne sont pas concernés : les failles des dépendances déjà publiées (signale-les au projet
concerné), les attaques nécessitant un accès administrateur au serveur, et les attaques par
déni de service volumétrique.

Le modèle de menace et les protections en place sont décrits dans [docs/securite.md](docs/securite.md).
