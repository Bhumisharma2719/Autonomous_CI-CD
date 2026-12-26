"""Thread-safe, in-memory server-side session storage for one process."""

from dataclasses import dataclass
import math
import secrets
import threading
import time

from services.auth_models import Principal, SessionGrant


class SessionCapacityError(RuntimeError):
    """Raised when no session slot is available after bounded expiry cleanup."""


@dataclass(frozen=True)
class _Session:
    principal: Principal
    expires_at: float


class SessionStore:
    """Store opaque random IDs server-side; this store is not persistent."""

    def __init__(
        self,
        ttl_seconds=3600,
        clock=time.monotonic,
        max_sessions=1000,
        cleanup_batch_size=128,
    ):
        if isinstance(ttl_seconds, bool) or not isinstance(ttl_seconds, (int, float)):
            raise ValueError("ttl_seconds must be a positive finite number")
        if not math.isfinite(ttl_seconds) or ttl_seconds < 1:
            raise ValueError("ttl_seconds must be a positive finite number")
        if isinstance(max_sessions, bool) or not isinstance(max_sessions, int) or max_sessions < 1:
            raise ValueError("max_sessions must be a positive integer")
        if (
            isinstance(cleanup_batch_size, bool)
            or not isinstance(cleanup_batch_size, int)
            or cleanup_batch_size < 1
        ):
            raise ValueError("cleanup_batch_size must be a positive integer")
        self._ttl_seconds = float(ttl_seconds)
        self._clock = clock
        self._max_sessions = max_sessions
        self._cleanup_batch_size = cleanup_batch_size
        self._lock = threading.RLock()
        self._sessions = {}

    @property
    def ttl_seconds(self):
        return int(self._ttl_seconds)

    def create(self, principal):
        if not isinstance(principal, Principal):
            raise TypeError("principal must be a Principal")
        with self._lock:
            now = self._clock()
            self._cleanup_expired(now)
            if len(self._sessions) >= self._max_sessions:
                raise SessionCapacityError("Session capacity reached")
            session_id = self._new_id()
            self._sessions[session_id] = _Session(
                principal=principal,
                expires_at=now + self._ttl_seconds,
            )
            return SessionGrant(session_id)

    def authenticate(self, session_id):
        if not isinstance(session_id, str) or not session_id:
            return None
        with self._lock:
            session = self._sessions.get(session_id)
            if session is None:
                return None
            if self._clock() >= session.expires_at:
                self._sessions.pop(session_id, None)
                return None
            return session.principal

    def rotate(self, session_id):
        """Atomically invalidate a live ID and issue a replacement ID."""
        if not isinstance(session_id, str) or not session_id:
            return None
        with self._lock:
            session = self._sessions.get(session_id)
            if session is None:
                return None
            self._sessions.pop(session_id, None)
            if self._clock() >= session.expires_at:
                return None
            replacement = self._new_id()
            self._sessions[replacement] = _Session(
                principal=session.principal,
                expires_at=self._clock() + self._ttl_seconds,
            )
            return SessionGrant(replacement)

    def invalidate(self, session_id):
        if not isinstance(session_id, str) or not session_id:
            return False
        with self._lock:
            return self._sessions.pop(session_id, None) is not None

    @staticmethod
    def _new_id():
        return secrets.token_urlsafe(32)

    def _cleanup_expired(self, now):
        """Remove at most one bounded batch of expired entries while locked."""
        expired = []
        for session_id, session in self._sessions.items():
            if now >= session.expires_at:
                expired.append(session_id)
            if len(expired) >= self._cleanup_batch_size:
                break
        for session_id in expired:
            self._sessions.pop(session_id, None)
