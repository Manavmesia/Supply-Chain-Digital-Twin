"""Create or update a login account.

Production starts with no users, so run this once after deployment:

    python -m scripts.create_user <username> --role admin
"""

import argparse
from getpass import getpass

from app.api.v1.auth import hash_password
from app.core import persistence

ROLES = ("admin", "operator", "analyst", "viewer")
MIN_PASSWORD_LENGTH = 12


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("username")
    parser.add_argument("--role", choices=ROLES, default="viewer")
    parser.add_argument("--full-name")
    args = parser.parse_args()

    password = getpass("Password: ")
    if len(password) < MIN_PASSWORD_LENGTH:
        parser.error(f"password must be at least {MIN_PASSWORD_LENGTH} characters")
    if password != getpass("Repeat password: "):
        parser.error("passwords do not match")

    persistence.save_user({
        "username": args.username,
        "password_hash": hash_password(password),
        "role": args.role,
        "full_name": args.full_name or args.username,
    })
    print(f"Saved user '{args.username}' with role '{args.role}'.")


if __name__ == "__main__":
    main()
