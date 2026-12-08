"""Gestion des comptes : trytoact-maker-users add|passwd|remove|list."""

from __future__ import annotations

import argparse
import getpass
import sys

from .auth import AuthError, UserStore, check_password
from .config import ConfigError, Settings


def _read_password(from_stdin: bool) -> str:
    if from_stdin:
        return sys.stdin.readline().rstrip("\n")
    first = getpass.getpass("Mot de passe (12 caractères minimum) : ")
    check_password(first)
    if getpass.getpass("Confirmation : ") != first:
        raise AuthError("Les deux mots de passe ne correspondent pas.")
    return first


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="trytoact-maker-users", description="Gère les comptes de la version web."
    )
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name, help_text in (("add", "créer un compte"), ("passwd", "changer un mot de passe")):
        p = sub.add_parser(name, help=help_text)
        p.add_argument("username")
        p.add_argument(
            "--password-stdin", action="store_true", help="lire le mot de passe sur l'entrée standard"
        )
    sub.add_parser("remove", help="supprimer un compte (ses sessions sont coupées)").add_argument("username")
    sub.add_parser("list", help="lister les comptes")
    a = ap.parse_args(argv)

    try:
        store = UserStore(Settings.from_env().users_file)
        if a.cmd == "list":
            for name in store.list():
                print(name)
        elif a.cmd == "remove":
            store.remove(a.username)
            print(f"Compte « {a.username} » supprimé.")
        else:
            password = _read_password(a.password_stdin)
            store.set_password(a.username, password, create=a.cmd == "add")
            print(f"Compte « {a.username} » {'créé' if a.cmd == 'add' else 'mis à jour'}.")
    except (AuthError, ConfigError) as e:
        print(f"Erreur : {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
