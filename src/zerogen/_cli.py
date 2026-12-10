"""The `zerogen` command: `zerogen login` and `zerogen logout`."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence

from ._errors import ZeroGenConnectionError, ZeroGenError
from ._login import LoginError, login, logout


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="zerogen", description="Sign in to the ZeroGen API.")
    commands = parser.add_subparsers(dest="command", required=True)
    sign_in = commands.add_parser(
        "login",
        help="Sign in through a browser with a device code.",
        description="Sign in through a browser with a device code. Clients then use the "
        "sign-in when they're given no API key and ZEROGEN_API_KEY isn't set.",
    )
    sign_in.add_argument(
        "--test", action="store_true", help="Sign in to test mode, which charges nothing."
    )
    sign_in.add_argument("--client-id", help="Your own app's client ID, in place of ZeroGen's.")
    sign_in.add_argument(
        "--no-browser", action="store_true", help="Print the link without opening a browser."
    )
    sign_out = commands.add_parser(
        "logout",
        help="Sign out on this machine.",
        description="Sign out on this machine. ZeroGen's Settings signs out everywhere.",
    )
    for command in (sign_in, sign_out):
        command.add_argument(
            "--base-url", help="The API's address. Defaults to ZEROGEN_BASE_URL, then production's."
        )
    args = parser.parse_args(argv)
    try:
        if args.command == "login":
            login(
                base_url=args.base_url,
                test=args.test,
                client_id=args.client_id,
                open_browser=not args.no_browser,
            )
        else:
            print("Signed out." if logout(base_url=args.base_url) else "Not signed in.")
    except (LoginError, ZeroGenError, ZeroGenConnectionError, ValueError) as error:
        print(f"zerogen: {error}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
    return 0
