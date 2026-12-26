"""Operator command to assign a known legacy dataset to an existing account."""

from argparse import ArgumentParser
from uuid import UUID

from sqlalchemy import select, update

from app.database.init_db import initialize_database
from app.database.session import SessionLocal
from app.models import Dataset, User


def main() -> None:
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", required=True, type=UUID)
    parser.add_argument("--email", required=True)
    args = parser.parse_args()
    initialize_database()
    with SessionLocal.begin() as db:
        owner = db.scalar(select(User.id).where(User.email == args.email.strip().lower()))
        if owner is None:
            parser.exit(1, "Account was not found. Register before assigning legacy data.\n")
        result = db.execute(update(Dataset).where(
            Dataset.dataset_id == str(args.dataset), Dataset.owner_id.is_(None),
        ).values(owner_id=owner))
        if result.rowcount != 1:
            parser.exit(1, "The dataset was not found or already has an owner.\n")
    print("Legacy dataset assigned.")


if __name__ == "__main__":
    main()
