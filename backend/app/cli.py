"""Small admin CLI.

    python -m app.cli create-user planner --token dev-planner-token [--role PLANNER]
    python -m app.cli replan          # recalculate every SKU's plan now
"""
from __future__ import annotations

import argparse

from sqlalchemy import select

from app.api.deps import hash_token
from app.config import get_settings
from app.db.models import User
from app.db.session import make_engine, make_session_factory


def create_user(username: str, token: str, role: str, display_name: str | None) -> None:
    factory = make_session_factory(make_engine(get_settings().database_url))
    with factory.begin() as s:
        user = s.scalar(select(User).where(User.username == username))
        if user is None:
            user = User(username=username, display_name=display_name or username.title(), role=role,
                        api_token_hash=hash_token(token))
            s.add(user)
            print(f"created user {username}")
        else:
            user.api_token_hash, user.role = hash_token(token), role
            print(f"updated token for {username}")


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    sub = parser.add_subparsers(dest="cmd", required=True)
    cu = sub.add_parser("create-user", help="create a user (or reset its token)")
    cu.add_argument("username")
    cu.add_argument("--token", required=True)
    cu.add_argument("--role", default="PLANNER", choices=["PLANNER", "SUPPORT", "ADMIN"])
    cu.add_argument("--display-name")
    sub.add_parser("replan", help="recalculate every SKU's plan now (the API also does this hourly)")
    args = parser.parse_args()
    if args.cmd == "replan":
        from app.services.replan import replan_all

        r = replan_all(make_session_factory(make_engine(get_settings().database_url)))
        print(f"{r.skus} SKUs, {r.skus_changed} changed, {r.promise_changes} promise changes, "
              f"{r.exception_changes} exception changes" + (f", failed SKUs {r.failed}" if r.failed else ""))
        return
    if args.cmd == "create-user":
        create_user(args.username, args.token, args.role, args.display_name)


if __name__ == "__main__":
    main()
