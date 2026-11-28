import sqlite3

import pytest

from kairpg.storage.db import (
    MigrationError,
    current_version,
    migrate,
    migration_files,
    open_database,
    transaction,
)


def make_migrations(tmp_path, files: dict[int, str]):
    directory = tmp_path / "migrations"
    directory.mkdir(exist_ok=True)
    for num, sql in files.items():
        (directory / f"{num:04d}_test.sql").write_text(sql)
    return directory


def test_fresh_database(tmp_path):
    db_path = tmp_path / "kai.db"
    conn = open_database(db_path)
    assert current_version(conn) == 4  # head: campaigns + conversations + characters + memories
    names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"campaign", "conversation", "message"} <= names
    assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    conn.close()


def test_reopen_is_idempotent_and_data_survives(tmp_path):
    db_path = tmp_path / "kai.db"
    conn = open_database(db_path)
    conn.execute("INSERT INTO campaign (name) VALUES ('persist me')")
    conn.close()
    conn = open_database(db_path)
    assert current_version(conn) == 4
    assert conn.execute("SELECT name FROM campaign").fetchone()[0] == "persist me"
    conn.close()


def test_upgrade_applies_new_migration_and_backs_up(tmp_path):
    db_path = tmp_path / "kai.db"
    first = make_migrations(tmp_path, {1: "CREATE TABLE a (id INTEGER PRIMARY KEY);"})
    conn = open_database(db_path, migrations_dir=first)
    conn.close()

    both = make_migrations(tmp_path, {2: "CREATE TABLE b (id INTEGER PRIMARY KEY);"})
    conn = sqlite3.connect(db_path)
    conn.isolation_level = None
    applied = migrate(conn, migrations_dir=both, db_path=db_path)
    assert applied == [2]
    assert current_version(conn) == 2  # fake migrations: 1 then 2
    conn.close()
    backups = list(tmp_path.glob("kai.db.bak-v1-*.db"))
    assert len(backups) == 1
    # the backup still contains the pre-upgrade schema only (table a, not b)
    import sqlite3 as _sqlite3
    bak = _sqlite3.connect(backups[0])
    tables = {r[0] for r in bak.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    bak.close()
    assert "a" in tables and "b" not in tables


def test_failed_migration_rolls_back_atomically(tmp_path):
    db_path = tmp_path / "kai.db"
    directory = make_migrations(
        tmp_path,
        {
            1: "CREATE TABLE a (id INTEGER PRIMARY KEY);",
            2: "CREATE TABLE broken (id INTEGER PRIMARY KEY);\nTHIS IS NOT SQL;",
        },
    )
    with pytest.raises(MigrationError):
        open_database(db_path, migrations_dir=directory)
    conn = sqlite3.connect(db_path)
    assert current_version(conn) == 1
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert "broken" not in tables
    conn.close()


def test_migrations_must_be_sequential(tmp_path):
    directory = make_migrations(tmp_path, {1: "SELECT 1;", 3: "SELECT 1;"})
    with pytest.raises(MigrationError, match="sequential"):
        migration_files(directory)


def test_migration_number_prefix_required(tmp_path):
    directory = tmp_path / "migrations"
    directory.mkdir()
    (directory / "oops.sql").write_text("SELECT 1;")
    with pytest.raises(MigrationError, match="4-digit"):
        migration_files(directory)


def test_transaction_helper_commits_and_rolls_back(db_conn):
    with transaction(db_conn):
        db_conn.execute("INSERT INTO campaign (name) VALUES ('kept')")
    with pytest.raises(RuntimeError), transaction(db_conn):
        db_conn.execute("INSERT INTO campaign (name) VALUES ('rolled back')")
        raise RuntimeError("boom")
    names = [r[0] for r in db_conn.execute("SELECT name FROM campaign")]
    assert names == ["kept"]
