"""Short-lived confirmation tokens bind apply requests to reviewed plans."""

import copy
import hashlib
import json
import secrets
import threading
import time
from dataclasses import dataclass


@dataclass(frozen=True)
class Confirmation:
    """One issued confirmation token and its immutable reviewed payload."""

    actor: str
    digest: str
    expires_at: float
    payload: dict


class ConfirmationStore:
    """In-memory one-time token store for dangerous host mutations."""

    def __init__(self, ttl_seconds: int = 120) -> None:
        self.ttl_seconds = ttl_seconds
        self.lock = threading.Lock()
        self.items: dict[str, Confirmation] = {}

    def issue(self, actor: str, plan: dict) -> tuple[str, int]:
        """Issue a token bound to an actor and exact plan."""
        token = secrets.token_urlsafe(24)
        expires_at = time.time() + self.ttl_seconds
        item = Confirmation(
            actor, _digest(plan), expires_at, copy.deepcopy(plan)
        )
        with self.lock:
            self._prune_locked()
            self.items[token] = item
        return token, int(expires_at)

    def consume(self, token: str, actor: str, plan: dict) -> bool:
        """Consume a matching non-expired token exactly once."""
        item = self._take(token)
        if not item:
            return False
        return item.actor == actor and item.digest == _digest(plan)

    def consume_payload(self, token: str, actor: str) -> dict | None:
        """Consume a token and return the exact reviewed payload for its actor."""
        item = self._take(token)
        if not item or item.actor != actor:
            return None
        return copy.deepcopy(item.payload)

    def _take(self, token: str) -> Confirmation | None:
        """Remove one non-expired token from the store exactly once."""
        with self.lock:
            self._prune_locked()
            return self.items.pop(token, None)

    def _prune_locked(self) -> None:
        """Delete expired tokens while the store lock is held."""
        now = time.time()
        expired = [token for token, item in self.items.items() if item.expires_at < now]
        for token in expired:
            self.items.pop(token, None)


def _digest(plan: dict) -> str:
    """Return stable SHA-256 for a JSON-ready plan."""
    payload = json.dumps(plan, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(payload).hexdigest()
