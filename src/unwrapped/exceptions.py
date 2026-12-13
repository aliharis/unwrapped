"""Expected failures raised by Unwrapped.

These are for conditions a person can act on. Programming errors are left as
ordinary exceptions. Messages should say what happened and the next step, and
must never include access tokens, refresh tokens, or authorisation codes.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from unwrapped.services.results import ImportResult


class UnwrappedError(Exception):
    """Base type for errors the CLI and library present directly."""


class ConfigError(UnwrappedError):
    """Configuration is missing or invalid."""


class PeriodError(UnwrappedError):
    """A date filter is invalid or contradicts another filter."""


class UsageError(UnwrappedError):
    """A command was called with arguments that cannot be fulfilled."""


class DatabaseError(UnwrappedError):
    """The local database could not be opened, migrated, or written."""


class HistoryImportError(UnwrappedError):
    """A streaming-history file or archive could not be imported."""

    def __init__(self, message: str, *, result: ImportResult | None = None) -> None:
        super().__init__(message)
        self.result = result


class AuthenticationError(UnwrappedError):
    """Spotify authentication is missing, expired, or was refused."""


class AuthorizationError(UnwrappedError):
    """Spotify refused access because of scopes, tier, or user limits."""


class RateLimitError(UnwrappedError):
    """Spotify rate-limited requests beyond the retry budget."""


class EndpointUnavailable(UnwrappedError):
    """A Spotify endpoint is not available to this application."""


class ProviderError(UnwrappedError):
    """A Spotify request failed for a reason other than authentication."""


class ExportError(UnwrappedError):
    """An export could not be written."""


class ReportError(UnwrappedError):
    """An HTML report could not be generated."""
