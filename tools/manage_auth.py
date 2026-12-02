"""Generate hashed Finova account configuration without storing plaintext passwords."""

import argparse
import getpass
import json
import sys

from utils.auth import ROLES, hash_password


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--username", required=True)
    parser.add_argument("--role", choices=ROLES, required=True)
    parser.add_argument(
        "--password",
        help="Password value; omit to enter it securely without echoing.",
    )
    return parser


def main() -> None:
    args = build_parser().parse_args()
    username = args.username.strip()
    if len(username) < 3 or len(username) > 100:
        raise SystemExit("Username must contain 3-100 characters.")

    password = args.password
    if password is None:
        password = getpass.getpass("Password: ")
        confirmation = getpass.getpass("Confirm password: ")
        if password != confirmation:
            raise SystemExit("Passwords do not match.")
    if not password:
        raise SystemExit("Password must not be empty.")

    try:
        password_hash = hash_password(password)
    except ValueError as error:
        raise SystemExit(str(error)) from error

    print(
        json.dumps(
            [
                {
                    "username": username,
                    "password_hash": password_hash,
                    "role": args.role,
                }
            ],
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
