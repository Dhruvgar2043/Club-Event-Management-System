import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path


def folder():
    directory = Path(os.getenv("CLUB_DATA", "data"))
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    return directory


@contextmanager
def connect():
    db = sqlite3.connect(folder() / "club.sqlite3", timeout=10)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    try:
        with db:
            yield db
    finally:
        db.close()


def initialize():
    with connect() as db:
        db.execute("PRAGMA journal_mode = WAL")
        db.executescript(Path(__file__).with_name("schema.sql").read_text())


def one(db, query, *args):
    return db.execute(query, args).fetchone()
