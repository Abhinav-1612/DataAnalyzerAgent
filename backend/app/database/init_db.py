"""Create tables and apply additive upgrades to existing installations."""

from uuid import uuid4

from sqlalchemy import inspect, text

from app.database.base import Base
from app.database.session import engine
from app.models import Conversation, Dataset  # noqa: F401 - register model metadata


def initialize_database() -> None:
    Base.metadata.create_all(bind=engine)
    _upgrade_legacy_datasets_table()


def _upgrade_legacy_datasets_table() -> None:
    """Add metadata and ownership without assigning existing private datasets."""
    if "datasets" not in inspect(engine).get_table_names():
        return

    existing_columns = {column["name"] for column in inspect(engine).get_columns("datasets")}
    additions = {
        "dataset_id": "VARCHAR(36)",
        "original_file_reference": "VARCHAR(1024) NOT NULL DEFAULT ''",
        "file_size_bytes": "INTEGER NOT NULL DEFAULT 0",
        "row_count": "INTEGER",
        "column_count": "INTEGER",
        "processing_status": "VARCHAR(32) NOT NULL DEFAULT 'ready'",
        "current_version": "INTEGER NOT NULL DEFAULT 1",
        "original_column_names": "JSON",
        "normalized_column_names": "JSON",
        "profile_json": "JSON",
        "owner_id": "INTEGER REFERENCES users(id)",
    }
    with engine.begin() as connection:
        for column_name, definition in additions.items():
            if column_name not in existing_columns:
                connection.execute(text(f"ALTER TABLE datasets ADD COLUMN {column_name} {definition}"))

        for row in connection.execute(text("SELECT id FROM datasets WHERE dataset_id IS NULL")).all():
            connection.execute(
                text("UPDATE datasets SET dataset_id = :dataset_id WHERE id = :id"),
                {"dataset_id": str(uuid4()), "id": row.id},
            )
        connection.execute(
            text("CREATE UNIQUE INDEX IF NOT EXISTS ix_datasets_dataset_id_unique ON datasets (dataset_id)")
        )
        connection.execute(text("CREATE INDEX IF NOT EXISTS ix_datasets_owner_created ON datasets (owner_id, created_at)"))
