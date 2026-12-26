"""Explicitly local development identity provider; not human authentication."""

from datetime import datetime, timezone

from config import AppConfig, ConfigurationError, is_loopback_host
from services.auth_models import Principal
from services.session_store import SessionStore


DEVELOPMENT_ISSUER = "urn:autonomous-ci-healing:development"


class DevelopmentIdentityProvider:
    """Issue a marked development principal only under validated local config."""

    provider_id = "development"
    is_development = True

    def __init__(self, config, session_store=None):
        if not isinstance(config, AppConfig):
            raise TypeError("config must be AppConfig")
        if config.auth_mode != "development":
            raise ConfigurationError("Development identity requires AUTH_MODE=development")
        if config.app_env == "production":
            raise ConfigurationError("Development identity is forbidden in production")
        if not is_loopback_host(config.host):
            raise ConfigurationError("Development identity requires a loopback HOST")
        self._sessions = session_store if session_store is not None else SessionStore()

    @property
    def session_ttl_seconds(self):
        return self._sessions.ttl_seconds

    def create_development_session(self):
        """Issue a clearly marked local principal for development only."""
        principal = Principal(
            issuer=DEVELOPMENT_ISSUER,
            subject="local-development-user",
            display_name="Local Development Identity",
            email=None,
            auth_method="development",
            authenticated_at=datetime.now(timezone.utc),
        )
        return self._sessions.create(principal)

    def authenticate_session(self, session_id):
        return self._sessions.authenticate(session_id)

    def invalidate_session(self, session_id):
        return self._sessions.invalidate(session_id)

    def rotate_session(self, session_id):
        return self._sessions.rotate(session_id)
