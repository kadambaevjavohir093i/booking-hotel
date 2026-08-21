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

CREATE TABLE IF NOT EXISTS guest_profiles (
    user_id    INTEGER PRIMARY KEY,
    first_name TEXT NOT NULL,
    last_name  TEXT NOT NULL,
    email      TEXT NOT NULL,
    phone      TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS orders (
    partner_order_id    TEXT PRIMARY KEY,
    created_at          TEXT    NOT NULL,
    user_id             INTEGER NOT NULL,
    order_id            INTEGER,
    status              TEXT    NOT NULL,
    hotel_name          TEXT    NOT NULL,
    checkin             TEXT    NOT NULL,
    checkout            TEXT    NOT NULL,
    amount              REAL,
    currency            TEXT,
    confirmation_number TEXT,
    error               TEXT
);
CREATE INDEX IF NOT EXISTS idx_orders_user ON orders(user_id, created_at DESC);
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

    # --- guest profile ------------------------------------------------------

    def save_profile(self, user_id: int, profile) -> None:
        with closing(self._connect()) as conn:
            conn.execute(
                """
                INSERT INTO guest_profiles (user_id, first_name, last_name, email, phone, updated_at)
                VALUES (?,?,?,?,?,?)
                ON CONFLICT(user_id) DO UPDATE SET
                    first_name = excluded.first_name,
                    last_name  = excluded.last_name,
                    email      = excluded.email,
                    phone      = excluded.phone,
                    updated_at = excluded.updated_at
                """,
                (
                    user_id,
                    profile.first_name,
                    profile.last_name,
                    profile.email,
                    profile.phone,
                    datetime.now(timezone.utc).isoformat(timespec="seconds"),
                ),
            )
            conn.commit()

    def get_profile(self, user_id: int):
        from .booking import GuestProfile

        with closing(self._connect()) as conn:
            row = conn.execute(
                "SELECT * FROM guest_profiles WHERE user_id = ?", (user_id,)
            ).fetchone()
        if row is None:
            return None
        return GuestProfile(
            first_name=row["first_name"],
            last_name=row["last_name"],
            email=row["email"],
            phone=row["phone"],
        )

    def delete_profile(self, user_id: int) -> None:
        with closing(self._connect()) as conn:
            conn.execute("DELETE FROM guest_profiles WHERE user_id = ?", (user_id,))
            conn.commit()

    # --- orders -------------------------------------------------------------

    def save_order(self, user_id: int, order) -> None:
        """Record an order. Keyed by partner_order_id so retries update in place."""
        with closing(self._connect()) as conn:
            conn.execute(
                """
                INSERT INTO orders (
                    partner_order_id, created_at, user_id, order_id, status, hotel_name,
                    checkin, checkout, amount, currency, confirmation_number, error
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
                ON CONFLICT(partner_order_id) DO UPDATE SET
                    order_id            = excluded.order_id,
                    status              = excluded.status,
                    confirmation_number = excluded.confirmation_number,
                    error               = excluded.error
                """,
                (
                    order.partner_order_id,
                    datetime.now(timezone.utc).isoformat(timespec="seconds"),
                    user_id,
                    order.order_id,
                    order.status,
                    order.hotel_name,
                    order.checkin,
                    order.checkout,
                    order.amount,
                    order.currency,
                    order.confirmation_number,
                    order.error,
                ),
            )
            conn.commit()

    def orders(self, user_id: int, limit: int = 10) -> list[sqlite3.Row]:
        with closing(self._connect()) as conn:
            return list(
                conn.execute(
                    "SELECT * FROM orders WHERE user_id = ? ORDER BY created_at DESC LIMIT ?",
                    (user_id, limit),
                )
            )

    def get_order(self, partner_order_id: str, user_id: int) -> sqlite3.Row | None:
        """Fetch one order, scoped to its owner so ids cannot be guessed."""
        with closing(self._connect()) as conn:
            return conn.execute(
                "SELECT * FROM orders WHERE partner_order_id = ? AND user_id = ?",
                (partner_order_id, user_id),
            ).fetchone()

    def set_order_status(self, partner_order_id: str, status: str) -> None:
        with closing(self._connect()) as conn:
            conn.execute(
                "UPDATE orders SET status = ? WHERE partner_order_id = ?",
                (status, partner_order_id),
            )
            conn.commit()
