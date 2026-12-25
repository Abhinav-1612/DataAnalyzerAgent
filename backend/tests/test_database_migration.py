from pathlib import Path

from sqlalchemy import create_engine, inspect, text

from app.database import init_db


def test_phase_one_dataset_table_receives_phase_two_columns(tmp_path: Path, monkeypatch) -> None:
    legacy_engine = create_engine(f"sqlite:///{tmp_path / 'legacy.db'}")
    with legacy_engine.begin() as connection:
        connection.execute(
            text(
                "CREATE TABLE datasets ("
                "id INTEGER PRIMARY KEY, name VARCHAR(255) NOT NULL, "
                "original_filename VARCHAR(255) NOT NULL, storage_path VARCHAR(1024) NOT NULL, "
                "created_at DATETIME NOT NULL)"
            )
        )
        connection.execute(
            text("INSERT INTO datasets (id, name, original_filename, storage_path, created_at) "
                 "VALUES (1, 'legacy', 'legacy.csv', '', CURRENT_TIMESTAMP)")
        )

    monkeypatch.setattr(init_db, "engine", legacy_engine)
    init_db.initialize_database()

    columns = {column["name"] for column in inspect(legacy_engine).get_columns("datasets")}
    assert {"dataset_id", "profile_json", "file_size_bytes", "current_version"}.issubset(columns)
    with legacy_engine.connect() as connection:
        row = connection.execute(text("SELECT dataset_id, processing_status FROM datasets WHERE id=1")).one()
    assert row.dataset_id
    assert row.processing_status == "ready"
    legacy_engine.dispose()
