"""SQLite record of every request the bot handled."""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS booking_requests (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at    TEXT    NOT NULL,
    user_id       INTEGER NOT NULL,
    username      TEXT,
    raw_message   TEXT    NOT NULL,
    address       TEXT    NOT NULL,
    checkin       TEXT    NOT NULL,
    checkout      TEXT    NOT NULL,
    nights        INTEGER NOT NULL,
    beds          INTEGER NOT NULL,
    rooms         INTEGER NOT NULL,
    provider      TEXT,
    search_url    TEXT,
    results       TEXT
);
CREATE INDEX IF NOT EXISTS idx_requests_user ON booking_requests(user_id, created_at DESC);
"""


class Storage:
    def __init__(self, path: str) -> None:
        self._path = Path(path)
        self._path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._connect()) as conn:
            conn.executescript(SCHEMA)
            conn.commit()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self._path)
        conn.row_factory = sqlite3.Row
        return conn

    def record(
        self,
        *,
        user_id: int,
        username: str | None,
        raw_message: str,
        request,
        provider: str,
        search_url: str,
        hotels,
    ) -> int:
        payload = json.dumps(
            [
                {"name": h.name, "url": h.url, "price": h.price, "currency": h.currency}
                for h in hotels
            ],
            ensure_ascii=False,
        )
        with closing(self._connect()) as conn:
            cursor = conn.execute(
                """
                INSERT INTO booking_requests (
                    created_at, user_id, username, raw_message, address,
                    checkin, checkout, nights, beds, rooms, provider, search_url, results
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    datetime.now(timezone.utc).isoformat(timespec="seconds"),
                    user_id,
                    username,
                    raw_message,
                    request.address,
                    request.checkin_date.isoformat(),
                    request.checkout_date.isoformat(),
                    request.nights,
                    request.beds,
                    request.rooms,
                    provider,
                    search_url,
                    payload,
                ),
            )
            conn.commit()
            return int(cursor.lastrowid)

    def history(self, user_id: int, limit: int = 5) -> list[sqlite3.Row]:
        with closing(self._connect()) as conn:
            return list(
                conn.execute(
                    "SELECT * FROM booking_requests WHERE user_id = ? "
                    "ORDER BY created_at DESC LIMIT ?",
                    (user_id, limit),
                )
            )
