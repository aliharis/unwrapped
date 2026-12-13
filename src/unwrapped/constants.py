"""Shared constants. Behavioural thresholds are part of the public methodology."""

from __future__ import annotations

PROVIDER_SPOTIFY = "spotify"

SOURCE_EXTENDED = "extended_history"
SOURCE_LEGACY = "streaming_history"
SOURCE_API_RECENT = "api_recently_played"
HISTORY_SOURCES = (SOURCE_EXTENDED, SOURCE_LEGACY)

MEDIA_TRACK = "track"
MEDIA_EPISODE = "episode"
MEDIA_AUDIOBOOK = "audiobook"

RECONCILE_PRIMARY = "primary"
RECONCILE_API_ONLY = "api_only"
RECONCILE_OVERLAP = "overlapping_api"

ORIGIN_IMPORT = "import"
ORIGIN_API = "api"

# Spotify's recently-played window is about 50 tracks. A URI match inside this
# window is treated as the same play as an imported history row.
OVERLAP_WINDOW_SECONDS = 900

# A qualified play. Shorter measured plays still count toward listening time.
QUALIFIED_PLAY_MS = 30_000

SESSION_GAP_SECONDS = 30 * 60
REDISCOVERY_DAYS = 180

METADATA_TTL_DAYS = 7
EXPORT_SCHEMA_VERSION = 1

MAX_ZIP_MEMBERS = 10_000
MAX_MEMBER_BYTES = 512 * 1024 * 1024
MAX_ARCHIVE_BYTES = 2 * 1024 * 1024 * 1024
MAX_COMPRESSION_RATIO = 100

LOCAL_ACCOUNT_ID = "account_local_spotify"

SPOTIFY_AUTH_URL = "https://accounts.spotify.com/authorize"
SPOTIFY_TOKEN_URL = "https://accounts.spotify.com/api/token"
SPOTIFY_API_BASE = "https://api.spotify.com/v1"

SPOTIFY_SCOPES = (
    "user-read-private",
    "user-read-recently-played",
    "user-top-read",
    "playlist-read-private",
)

TOP_TIME_RANGES = ("short_term", "medium_term", "long_term")
