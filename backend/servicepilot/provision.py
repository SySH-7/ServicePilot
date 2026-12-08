"""Interactive first-workspace provisioning for a database without demo users."""
import argparse
import getpass
import sys

from fastapi import HTTPException
from pydantic import ValidationError

from .db import SessionLocal
from .workspace_api import NewWorkspace, commit_unique, provision_workspace


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--name", required=True)
    parser.add_argument("--slug", required=True)
    parser.add_argument("--email", required=True)
    args = parser.parse_args()
    if not sys.stdin.isatty():
        parser.error("Run in a terminal so the initial password can be entered without echo.")
    password = getpass.getpass("Initial reviewer password: ")
    if password != getpass.getpass("Confirm password: "):
        parser.error("Passwords did not match.")
    try:
        data = NewWorkspace(name=args.name, slug=args.slug, admin_email=args.email, admin_password=password)
        with SessionLocal() as db:
            tenant, _ = provision_workspace(db, data)
            commit_unique(db)
            print(f"Workspace {tenant.slug} created.")
    except ValidationError:
        parser.error("Check the workspace name, slug, email and password requirements.")
    except HTTPException as error:
        parser.error(error.detail)


if __name__ == "__main__":
    main()
