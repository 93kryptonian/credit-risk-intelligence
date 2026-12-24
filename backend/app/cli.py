"""``creditrisk-admin``: migrations, bootstrap, model registration, seed data, users."""

from __future__ import annotations

import argparse
import os
import secrets
import sys
from pathlib import Path

from app import bootstrap, seed
from app.config import get_settings
from app.db import make_session_factory
from app.migrate import upgrade_to_head
from app.models import ROLE_ADMIN, ROLE_ANALYST
from app.services.runtime import ModelRuntime


def cmd_migrate(args) -> None:
    upgrade_to_head(get_settings().database_url)
    print("database is at the latest migration")


def _password() -> tuple[str, bool]:
    given = os.environ.get("CRI_SEED_PASSWORD")
    return (given, False) if given else (secrets.token_urlsafe(12), True)


def cmd_bootstrap(args) -> None:
    settings = get_settings()
    factory = make_session_factory(settings.database_url)
    runtime = ModelRuntime(settings.bundle_dir)
    with factory() as session:
        bootstrap.ensure_reference_data(session)
        rule = bootstrap.ensure_rule_set(session)
        print(f"reference data ready; rule set {rule.rule_set_key} v{rule.version} active")
        password, generated = _password()
        users = seed.seed_users(session, password)
        print("demonstration users: " + ", ".join(sorted(users)))
        if generated:
            print(f"generated password (shown once): {password}")
        if args.digests:
            for line in bootstrap.register_bundles_from_digests(
                session, runtime, Path(args.digests), users["admin"]
            ):
                print("model registered:", line)


def cmd_seed(args) -> None:
    settings = get_settings()
    factory = make_session_factory(settings.database_url)
    runtime = ModelRuntime(settings.bundle_dir)
    with factory() as session:
        from sqlalchemy import select

        from app.models import User

        users = {u.username: u for u in session.scalars(select(User))}
        missing = {"admin", "analyst", "analyst2", "analyst3"} - set(users)
        if missing:
            sys.exit("Run `creditrisk-admin bootstrap` first (demonstration users are missing).")
        try:
            result = seed.seed_applications(session, runtime, settings, users, args.count)
        except RuntimeError as exc:
            sys.exit(str(exc))
        print("seed result:", result)


def cmd_create_user(args) -> None:
    settings = get_settings()
    factory = make_session_factory(settings.database_url)
    password = os.environ.get("CRI_NEW_USER_PASSWORD")
    if not password:
        sys.exit("Set CRI_NEW_USER_PASSWORD in the environment (it is never taken from arguments).")
    with factory() as session:
        bootstrap.ensure_user(session, args.username, args.display_name, password, args.role)
    print(f"user {args.username} ({args.role}) ready")


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(prog="creditrisk-admin")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("migrate", help="apply database migrations").set_defaults(func=cmd_migrate)
    b = sub.add_parser(
        "bootstrap", help="reference data, rule set, demonstration users, optional model registration"
    )
    b.add_argument("--digests", help="path to a training run's bundle_digests.json (inside CRI_BUNDLE_DIR)")
    b.set_defaults(func=cmd_bootstrap)
    s = sub.add_parser("seed", help="create synthetic demonstration applications (needs a registered model)")
    s.add_argument("--count", type=int, default=seed.DEFAULT_COUNT)
    s.set_defaults(func=cmd_seed)
    u = sub.add_parser("create-user", help="create a user; password from CRI_NEW_USER_PASSWORD")
    u.add_argument("username")
    u.add_argument("display_name")
    u.add_argument("--role", choices=[ROLE_ANALYST, ROLE_ADMIN], default=ROLE_ANALYST)
    u.set_defaults(func=cmd_create_user)
    args = parser.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
