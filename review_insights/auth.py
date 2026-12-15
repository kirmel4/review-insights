"""Local account storage for the single-host Streamlit application."""

import hashlib
import hmac
import os
import re
import sqlite3
import uuid
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
_USERNAME = re.compile(r"^[a-zA-Z0-9_.-]{3,40}$")
_ITERATIONS = 310_000


def database_path() -> Path:
    base = Path(os.environ.get("ARTIFACTS_DIR", "artifacts"))
    if not base.is_absolute():
        base = PROJECT_ROOT / base
    return base / "accounts.sqlite3"


def _connect() -> sqlite3.Connection:
    path = database_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, timeout=10)
    connection.execute(
        "CREATE TABLE IF NOT EXISTS accounts ("
        "id TEXT PRIMARY KEY, username TEXT NOT NULL UNIQUE, "
        "salt BLOB NOT NULL, password_hash BLOB NOT NULL)"
    )
    return connection


def register(username: str, password: str) -> str:
    username = username.strip().lower()
    if not _USERNAME.fullmatch(username):
        raise ValueError("Логин: 3–40 латинских букв, цифр, точек, дефисов или подчёркиваний.")
    if not 12 <= len(password) <= 256:
        raise ValueError("Пароль должен содержать от 12 до 256 символов.")
    user_id = uuid.uuid4().hex
    salt = os.urandom(32)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, _ITERATIONS)
    try:
        with _connect() as connection:
            connection.execute(
                "INSERT INTO accounts (id, username, salt, password_hash) VALUES (?, ?, ?, ?)",
                (user_id, username, salt, digest),
            )
    except sqlite3.IntegrityError as exc:
        raise ValueError("Такой логин уже занят.") from exc
    return user_id


def login(username: str, password: str) -> str | None:
    username = username.strip().lower()
    if not _USERNAME.fullmatch(username) or not password:
        return None
    with _connect() as connection:
        row = connection.execute(
            "SELECT id, salt, password_hash FROM accounts WHERE username = ?", (username,)
        ).fetchone()
    if row is None:
        return None
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), row[1], _ITERATIONS)
    return row[0] if hmac.compare_digest(digest, row[2]) else None


def reports_dir(user_id: str) -> Path:
    if not re.fullmatch(r"[0-9a-f]{32}", user_id):
        raise ValueError("Invalid user ID")
    return database_path().parent / "users" / user_id / "reports"


def bulk_dir(user_id: str) -> Path:
    if not re.fullmatch(r"[0-9a-f]{32}", user_id):
        raise ValueError("Invalid user ID")
    return database_path().parent / "users" / user_id / "bulk"
