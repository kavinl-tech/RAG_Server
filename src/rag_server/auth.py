from __future__ import annotations

import hashlib
import re
import secrets
import sqlite3
import threading
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal

from pwdlib import PasswordHash


UserRole = Literal["admin", "user"]
USERNAME_PATTERN = re.compile(r"^[A-Za-z0-9_.-]{3,32}$")


class AccountError(ValueError):
    """A safe, user-facing account operation error."""


@dataclass(frozen=True)
class Principal:
    user_id: str | None
    username: str
    display_name: str
    role: UserRole
    auth_method: Literal["session", "api_key", "anonymous"]

    @property
    def is_admin(self) -> bool:
        return self.role == "admin"


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _timestamp(value: datetime | None = None) -> str:
    return (value or _utc_now()).isoformat(timespec="seconds")


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


class AuthService:
    """SQLite-backed users and revocable browser sessions."""

    def __init__(self, db_path: Path, session_ttl_hours: int = 24) -> None:
        self._connection = sqlite3.connect(db_path, check_same_thread=False)
        self._connection.row_factory = sqlite3.Row
        self._connection.execute("PRAGMA journal_mode=WAL")
        self._connection.execute("PRAGMA foreign_keys=ON")
        self._lock = threading.RLock()
        self._password_hash = PasswordHash.recommended()
        self._dummy_hash = self._password_hash.hash(
            "rag-dummy-password-for-constant-work"
        )
        self._session_ttl = timedelta(hours=session_ttl_hours)
        self._initialize_schema()

    def _initialize_schema(self) -> None:
        with self._lock, self._connection:
            self._connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS users (
                    user_id TEXT PRIMARY KEY,
                    username TEXT NOT NULL COLLATE NOCASE UNIQUE,
                    display_name TEXT NOT NULL,
                    password_hash TEXT NOT NULL,
                    role TEXT NOT NULL CHECK (role IN ('admin', 'user')),
                    enabled INTEGER NOT NULL DEFAULT 1 CHECK (enabled IN (0, 1)),
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS auth_sessions (
                    token_hash TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    expires_at TEXT NOT NULL,
                    FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE CASCADE
                );

                CREATE INDEX IF NOT EXISTS idx_auth_sessions_user
                    ON auth_sessions(user_id);
                CREATE INDEX IF NOT EXISTS idx_auth_sessions_expires
                    ON auth_sessions(expires_at);
                """
            )

    @staticmethod
    def _user_dict(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "user_id": row["user_id"],
            "username": row["username"],
            "display_name": row["display_name"],
            "role": row["role"],
            "enabled": bool(row["enabled"]),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def has_users(self) -> bool:
        with self._lock:
            row = self._connection.execute(
                "SELECT EXISTS(SELECT 1 FROM users) AS present"
            ).fetchone()
        return bool(row["present"])

    def bootstrap_admin(
        self,
        username: str | None,
        password: str | None,
        display_name: str,
    ) -> bool:
        if not username and not password:
            return False
        if not username or not password:
            raise AccountError(
                "bootstrap admin username and password must be configured together"
            )
        with self._lock:
            if self.has_users():
                return False
            self.create_user(
                username=username,
                password=password,
                display_name=display_name,
                role="admin",
            )
        return True

    def list_users(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._connection.execute(
                """
                SELECT user_id, username, display_name, role, enabled,
                       created_at, updated_at
                FROM users
                ORDER BY CASE role WHEN 'admin' THEN 0 ELSE 1 END,
                         username COLLATE NOCASE
                """
            ).fetchall()
        return [self._user_dict(row) for row in rows]

    def create_user(
        self,
        *,
        username: str,
        password: str,
        display_name: str,
        role: UserRole,
    ) -> dict[str, Any]:
        username = username.strip()
        display_name = display_name.strip()
        if not USERNAME_PATTERN.fullmatch(username):
            raise AccountError(
                "username must be 3-32 letters, numbers, dots, underscores, or hyphens"
            )
        if not 1 <= len(display_name) <= 80:
            raise AccountError("display name must be 1-80 characters")
        if not 12 <= len(password) <= 256:
            raise AccountError("password must be 12-256 characters")
        if role not in ("admin", "user"):
            raise AccountError("invalid account role")
        user_id = str(uuid.uuid4())
        now = _timestamp()
        password_hash = self._password_hash.hash(password)
        try:
            with self._lock, self._connection:
                self._connection.execute(
                    """
                    INSERT INTO users (
                        user_id, username, display_name, password_hash,
                        role, enabled, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, 1, ?, ?)
                    """,
                    (
                        user_id,
                        username,
                        display_name,
                        password_hash,
                        role,
                        now,
                        now,
                    ),
                )
        except sqlite3.IntegrityError as exc:
            raise AccountError("username already exists") from exc
        return self.get_user(user_id)

    def get_user(self, user_id: str) -> dict[str, Any]:
        with self._lock:
            row = self._connection.execute(
                """
                SELECT user_id, username, display_name, role, enabled,
                       created_at, updated_at
                FROM users WHERE user_id = ?
                """,
                (user_id,),
            ).fetchone()
        if row is None:
            raise AccountError("account not found")
        return self._user_dict(row)

    def _enabled_admin_count(self) -> int:
        row = self._connection.execute(
            "SELECT COUNT(*) AS total FROM users WHERE role = 'admin' AND enabled = 1"
        ).fetchone()
        return int(row["total"])

    def update_user(
        self,
        user_id: str,
        *,
        display_name: str | None,
        role: UserRole | None,
        enabled: bool | None,
        actor_user_id: str | None,
    ) -> dict[str, Any]:
        with self._lock, self._connection:
            current = self._connection.execute(
                "SELECT * FROM users WHERE user_id = ?", (user_id,)
            ).fetchone()
            if current is None:
                raise AccountError("account not found")

            next_role = role or current["role"]
            next_enabled = bool(current["enabled"]) if enabled is None else enabled
            removes_enabled_admin = (
                current["role"] == "admin"
                and bool(current["enabled"])
                and (next_role != "admin" or not next_enabled)
            )
            if removes_enabled_admin and self._enabled_admin_count() <= 1:
                raise AccountError("the last enabled administrator cannot be disabled")
            if actor_user_id == user_id and not next_enabled:
                raise AccountError("you cannot disable your own account")

            next_name = (
                display_name.strip()
                if display_name is not None
                else current["display_name"]
            )
            if not next_name:
                raise AccountError("display name cannot be empty")
            self._connection.execute(
                """
                UPDATE users
                SET display_name = ?, role = ?, enabled = ?, updated_at = ?
                WHERE user_id = ?
                """,
                (next_name, next_role, int(next_enabled), _timestamp(), user_id),
            )
            if not next_enabled:
                self._connection.execute(
                    "DELETE FROM auth_sessions WHERE user_id = ?", (user_id,)
                )
        return self.get_user(user_id)

    def delete_user(self, user_id: str, *, actor_user_id: str | None) -> None:
        if actor_user_id == user_id:
            raise AccountError("you cannot delete your own account")
        with self._lock, self._connection:
            current = self._connection.execute(
                "SELECT role, enabled FROM users WHERE user_id = ?", (user_id,)
            ).fetchone()
            if current is None:
                raise AccountError("account not found")
            if (
                current["role"] == "admin"
                and bool(current["enabled"])
                and self._enabled_admin_count() <= 1
            ):
                raise AccountError("the last enabled administrator cannot be deleted")
            self._connection.execute("DELETE FROM users WHERE user_id = ?", (user_id,))

    def authenticate(
        self, username: str, password: str
    ) -> tuple[str, str, dict[str, Any]] | None:
        with self._lock:
            row = self._connection.execute(
                "SELECT * FROM users WHERE username = ? COLLATE NOCASE",
                (username.strip(),),
            ).fetchone()
        candidate_hash = row["password_hash"] if row is not None else self._dummy_hash
        valid = self._password_hash.verify(password, candidate_hash)
        if row is None or not valid or not bool(row["enabled"]):
            return None

        token = secrets.token_urlsafe(48)
        created = _utc_now()
        expires = created + self._session_ttl
        with self._lock, self._connection:
            self._connection.execute(
                "DELETE FROM auth_sessions WHERE expires_at <= ?", (_timestamp(created),)
            )
            self._connection.execute(
                """
                INSERT INTO auth_sessions (token_hash, user_id, created_at, expires_at)
                VALUES (?, ?, ?, ?)
                """,
                (_token_hash(token), row["user_id"], _timestamp(created), _timestamp(expires)),
            )
        return token, _timestamp(expires), self._user_dict(row)

    def principal_for_token(self, token: str) -> Principal | None:
        with self._lock:
            row = self._connection.execute(
                """
                SELECT u.user_id, u.username, u.display_name, u.role, u.enabled,
                       s.expires_at
                FROM auth_sessions AS s
                JOIN users AS u ON u.user_id = s.user_id
                WHERE s.token_hash = ?
                """,
                (_token_hash(token),),
            ).fetchone()
        if row is None:
            return None
        if not bool(row["enabled"]) or row["expires_at"] <= _timestamp():
            self.revoke_session(token)
            return None
        return Principal(
            user_id=row["user_id"],
            username=row["username"],
            display_name=row["display_name"],
            role=row["role"],
            auth_method="session",
        )

    def revoke_session(self, token: str) -> None:
        with self._lock, self._connection:
            self._connection.execute(
                "DELETE FROM auth_sessions WHERE token_hash = ?", (_token_hash(token),)
            )

    def change_password(
        self, user_id: str, current_password: str, new_password: str
    ) -> None:
        with self._lock, self._connection:
            row = self._connection.execute(
                "SELECT password_hash FROM users WHERE user_id = ?", (user_id,)
            ).fetchone()
            if row is None or not self._password_hash.verify(
                current_password, row["password_hash"] if row else self._dummy_hash
            ):
                raise AccountError("current password is incorrect")
            self._connection.execute(
                "UPDATE users SET password_hash = ?, updated_at = ? WHERE user_id = ?",
                (self._password_hash.hash(new_password), _timestamp(), user_id),
            )
            self._connection.execute(
                "DELETE FROM auth_sessions WHERE user_id = ?", (user_id,)
            )

    def close(self) -> None:
        with self._lock:
            self._connection.close()
