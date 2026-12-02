"""Create or restore a safe SQLite backup for Finova."""

import argparse
import shutil
import sqlite3
from contextlib import closing
from pathlib import Path

from database.db_connection import DATABASE_PATH


def create_backup(source: Path, destination: Path) -> None:
    if not source.exists():
        raise SystemExit(f"Database does not exist: {source}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists():
        raise SystemExit(f"Backup destination already exists: {destination}")

    with closing(sqlite3.connect(source)) as source_connection:
        integrity = source_connection.execute("PRAGMA integrity_check").fetchone()[0]
        if integrity != "ok":
            raise SystemExit(f"Source database failed integrity check: {integrity}")
        with closing(sqlite3.connect(destination)) as backup_connection:
            source_connection.backup(backup_connection)


def restore_backup(backup: Path, destination: Path) -> None:
    if not backup.exists():
        raise SystemExit(f"Backup does not exist: {backup}")
    if destination.exists():
        raise SystemExit(
            f"Restore destination already exists: {destination}. "
            "Move or remove it before restoring."
        )
    with closing(sqlite3.connect(backup)) as backup_connection:
        integrity = backup_connection.execute("PRAGMA integrity_check").fetchone()[0]
        if integrity != "ok":
            raise SystemExit(f"Backup failed integrity check: {integrity}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(backup, destination)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)

    create_parser = subparsers.add_parser("create", help="Create an integrity-checked backup")
    create_parser.add_argument("destination", type=Path)

    restore_parser = subparsers.add_parser("restore", help="Restore a verified backup")
    restore_parser.add_argument("backup", type=Path)
    restore_parser.add_argument("destination", nargs="?", type=Path)
    return parser


def main() -> None:
    args = build_parser().parse_args()
    if args.command == "create":
        create_backup(DATABASE_PATH, args.destination)
        print(f"Created backup: {args.destination}")
    else:
        destination = args.destination or DATABASE_PATH
        restore_backup(args.backup, destination)
        print(f"Restored backup: {args.backup} -> {destination}")


if __name__ == "__main__":
    main()
