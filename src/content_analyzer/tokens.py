"""Manage capture tokens from the command line.

python -m content_analyzer.tokens create shortcut   # prints the token once
python -m content_analyzer.tokens list
python -m content_analyzer.tokens revoke shortcut
"""

import argparse
import sys
from datetime import UTC, datetime

from sqlalchemy import select

from content_analyzer.auth import hash_token, new_token
from content_analyzer.db import get_sessionmaker
from content_analyzer.models import CaptureToken


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="content_analyzer.tokens")
    sub = parser.add_subparsers(dest="cmd", required=True)
    create = sub.add_parser("create", help="create a token for a client (shortcut, extension, ...)")
    create.add_argument("client")
    revoke = sub.add_parser("revoke", help="revoke a client's token")
    revoke.add_argument("client")
    sub.add_parser("list", help="list clients")
    args = parser.parse_args(argv)

    with get_sessionmaker()() as session:
        if args.cmd == "create":
            existing = session.scalar(
                select(CaptureToken).where(CaptureToken.client_name == args.client)
            )
            if existing is not None and existing.revoked_at is None:
                print(f"{args.client} already has an active token; revoke it first.")
                return 1
            token = new_token()
            if existing is None:
                session.add(CaptureToken(client_name=args.client, token_hash=hash_token(token)))
            else:  # re-issue for a revoked client
                existing.token_hash = hash_token(token)
                existing.revoked_at = None
                existing.last_used_at = None
            session.commit()
            print(f"Token for {args.client} (shown once, store it now):\n{token}")
        elif args.cmd == "revoke":
            row = session.scalar(
                select(CaptureToken).where(CaptureToken.client_name == args.client)
            )
            if row is None:
                print(f"no token for {args.client}")
                return 1
            row.revoked_at = datetime.now(UTC)
            session.commit()
            print(f"revoked {args.client}")
        else:
            for row in session.scalars(select(CaptureToken).order_by(CaptureToken.client_name)):
                state = "revoked" if row.revoked_at else "active"
                print(f"{row.client_name}\t{state}\tlast used: {row.last_used_at or 'never'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
