# Contribuer

Merci de l'intérêt que tu portes au projet !

## Signaler un bug ou proposer une idée

Ouvre un [ticket](https://github.com/basileferi/trytoact-maker/issues/new/choose) avec le
modèle adapté. Pour une faille de sécurité, suis plutôt [SECURITY.md](SECURITY.md).

## Branches

- `main` : version stable, publiée avec des tags (`v1.0.0`, …).
- `develop` : développement en cours. Les contributions partent de `develop` et y reviennent
  par pull request.

## Installer l'environnement

Prérequis : Python 3.12, `ffmpeg` et [uv](https://github.com/astral-sh/uv).

```bash
uv venv --python 3.12 .venv
VIRTUAL_ENV=.venv uv pip install --index-strategy unsafe-best-match \
    --extra-index-url https://download.pytorch.org/whl/cpu -e ".[ml,dev]"
```

Sans l'extra `ml`, tout fonctionne sauf la conversion elle-même (suffisant pour les tests).

## Avant d'ouvrir une pull request

```bash
.venv/bin/ruff check src tests
.venv/bin/ruff format src tests
.venv/bin/pytest
```

- Une pull request = un changement cohérent, avec des tests pour les nouveaux comportements.
- Messages de commit en anglais, à l'impératif (`Add …`, `Fix …`).
- Toute entrée venant de l'extérieur (fichier, lien, champ de formulaire) doit être validée
  côté serveur ; n'utilise jamais `innerHTML` côté navigateur.

## Mettre à jour les dépendances

Modifie `pyproject.toml`, puis régénère le fichier figé :

```bash
uv pip compile pyproject.toml --extra ml -o requirements.lock --generate-hashes \
    --python-version 3.12 --python-platform x86_64-manylinux_2_28 \
    --index-strategy unsafe-best-match --extra-index-url https://download.pytorch.org/whl/cpu
```

## Licence

En contribuant, tu acceptes que ta contribution soit publiée sous la
[licence Apache 2.0](LICENSE).
