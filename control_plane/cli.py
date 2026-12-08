"""Central Manager admin commands (run on the central server).

    py cli.py create-user <name> [--admin]
    py cli.py set-password <name>
"""

import argparse
import asyncio
import getpass
import sys

from tortoise import Tortoise

import usm_path  # noqa: F401
from app.auth.models import AuthToken, User
from app.auth.services import hash_password
from database.config import TORTOISE_ORM
from settings.settings import settings


def ask_password() -> str:
    pw = getpass.getpass("password (min 8 chars): ")
    if len(pw) < 8 or pw != getpass.getpass("repeat: "):
        sys.exit("passwords do not match or are too short")
    return pw


async def run(args) -> None:
    settings.ensure_dirs()
    await Tortoise.init(config=TORTOISE_ORM)
    await Tortoise.generate_schemas(safe=True)
    try:
        if args.cmd == "create-user":
            if await User.exists(username=args.name):
                sys.exit(f"user '{args.name}' already exists")
            await User.create(username=args.name, password_hash=hash_password(ask_password()), is_admin=args.admin)
            print(f"user '{args.name}' created" + (" (admin)" if args.admin else ""))
        elif args.cmd == "set-password":
            user = await User.get_or_none(username=args.name)
            if user is None:
                sys.exit(f"user '{args.name}' not found")
            user.password_hash = hash_password(ask_password())
            await user.save(update_fields=["password_hash"])
            await AuthToken.filter(user=user).delete()
            print(f"password of '{args.name}' changed (all sessions logged out)")
    finally:
        await Tortoise.close_connections()


def main() -> None:
    p = argparse.ArgumentParser(prog="usm-central")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("create-user")
    s.add_argument("name")
    s.add_argument("--admin", action="store_true")
    s = sub.add_parser("set-password")
    s.add_argument("name")
    asyncio.run(run(p.parse_args()))


if __name__ == "__main__":
    main()
