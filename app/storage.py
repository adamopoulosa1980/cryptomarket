"""User persistence: a small JSON-backed store guarded by an asyncio lock.

This is intentionally simple (a single JSON file) so the demo runs with zero
external services. All mutations go through `with_user()` / `save()` under the
lock to keep buy/sell operations atomic.
"""
from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timezone
from typing import Optional

from . import config
from .models import User

log = logging.getLogger("storage")


class UserStore:
    def __init__(self) -> None:
        self._users: dict[str, User] = {}
        self._lock = asyncio.Lock()

    # ---- lifecycle -------------------------------------------------------- #
    def load(self) -> None:
        """Load from disk (sync, called at startup) and seed default users."""
        if config.USERS_FILE.exists():
            try:
                raw = json.loads(config.USERS_FILE.read_text(encoding="utf-8"))
                self._users = {name: User(**data) for name, data in raw.items()}
                log.info("Loaded %d users from %s", len(self._users), config.USERS_FILE)
            except (ValueError, TypeError) as exc:
                log.error("Failed to parse %s: %s — starting empty", config.USERS_FILE, exc)
                self._users = {}
        for name in config.SEED_USERS:
            if name not in self._users:
                self._users[name] = _new_user(name)
                log.info("Seeded user %s", name)
        self._flush()

    def _flush(self) -> None:
        payload = {name: u.model_dump() for name, u in self._users.items()}
        tmp = config.USERS_FILE.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")
        tmp.replace(config.USERS_FILE)

    # ---- read ------------------------------------------------------------- #
    def get(self, username: str) -> Optional[User]:
        return self._users.get(username)

    def all(self) -> list[User]:
        return list(self._users.values())

    def exists(self, username: str) -> bool:
        return username in self._users

    # ---- write ------------------------------------------------------------ #
    async def create(self, username: str, initial_balance: Optional[float] = None) -> User:
        async with self._lock:
            if username in self._users:
                raise ValueError(f"User '{username}' already exists")
            user = _new_user(username, initial_balance)
            self._users[username] = user
            self._flush()
            return user

    async def save(self, user: User) -> None:
        async with self._lock:
            self._users[user.username] = user
            self._flush()

    @property
    def lock(self) -> asyncio.Lock:
        return self._lock


def _new_user(username: str, initial_balance: Optional[float] = None) -> User:
    return User(
        username=username,
        fiat_currency=config.FIAT_CURRENCY,
        fiat_balance=config.INITIAL_FIAT_BALANCE if initial_balance is None else initial_balance,
        created_at=datetime.now(tz=timezone.utc).timestamp(),
    )


# Module-level singleton.
store = UserStore()
