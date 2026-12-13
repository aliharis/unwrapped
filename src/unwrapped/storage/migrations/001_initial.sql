CREATE TABLE providers (
    id VARCHAR PRIMARY KEY,
    display_name VARCHAR NOT NULL
);

INSERT INTO providers (id, display_name) VALUES ('spotify', 'Spotify');

CREATE TABLE accounts (
    id VARCHAR PRIMARY KEY,
    provider_id VARCHAR NOT NULL,
    external_id VARCHAR,
    display_name VARCHAR,
    origin VARCHAR NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL,
    UNIQUE (provider_id, external_id)
);

CREATE TABLE artists (
    id VARCHAR PRIMARY KEY,
    provider_id VARCHAR NOT NULL,
    external_id VARCHAR,
    name VARCHAR NOT NULL,
    name_key VARCHAR NOT NULL,
    origin VARCHAR NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL,
    UNIQUE (provider_id, name_key)
);

CREATE TABLE albums (
    id VARCHAR PRIMARY KEY,
    provider_id VARCHAR NOT NULL,
    external_id VARCHAR,
    name VARCHAR NOT NULL,
    name_key VARCHAR NOT NULL,
    artist_key VARCHAR NOT NULL,
    artist_name VARCHAR,
    origin VARCHAR NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL,
    UNIQUE (provider_id, name_key, artist_key)
);

CREATE TABLE tracks (
    id VARCHAR PRIMARY KEY,
    provider_id VARCHAR NOT NULL,
    external_id VARCHAR,
    uri VARCHAR,
    name VARCHAR NOT NULL,
    name_key VARCHAR NOT NULL,
    artist_key VARCHAR NOT NULL,
    artist_name VARCHAR,
    album_key VARCHAR NOT NULL,
    album_name VARCHAR,
    album_id VARCHAR,
    uri_key VARCHAR NOT NULL,
    origin VARCHAR NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL,
    UNIQUE (provider_id, name_key, artist_key, album_key, uri_key)
);

CREATE TABLE track_artists (
    track_id VARCHAR NOT NULL,
    artist_id VARCHAR NOT NULL,
    position INTEGER NOT NULL,
    role VARCHAR NOT NULL,
    PRIMARY KEY (track_id, artist_id, role)
);

CREATE TABLE import_batches (
    id VARCHAR PRIMARY KEY,
    source_label VARCHAR NOT NULL,
    source_sha256 VARCHAR NOT NULL,
    source_kind VARCHAR NOT NULL,
    status VARCHAR NOT NULL,
    records_read INTEGER NOT NULL,
    records_inserted INTEGER NOT NULL,
    records_skipped INTEGER NOT NULL,
    started_at TIMESTAMP WITH TIME ZONE NOT NULL,
    finished_at TIMESTAMP WITH TIME ZONE,
    message VARCHAR
);

CREATE INDEX import_batches_sha ON import_batches (source_sha256);

CREATE TABLE sync_runs (
    id VARCHAR PRIMARY KEY,
    provider_id VARCHAR NOT NULL,
    started_at TIMESTAMP WITH TIME ZONE NOT NULL,
    finished_at TIMESTAMP WITH TIME ZONE,
    status VARCHAR NOT NULL,
    events_added INTEGER NOT NULL DEFAULT 0,
    cursor_after VARCHAR,
    coverage_gap BOOLEAN NOT NULL DEFAULT FALSE,
    message VARCHAR
);

CREATE TABLE listening_events (
    id VARCHAR PRIMARY KEY,
    provider_id VARCHAR NOT NULL,
    account_id VARCHAR,
    track_id VARCHAR,
    track_name VARCHAR,
    artist_name VARCHAR,
    album_name VARCHAR,
    track_uri VARCHAR,
    played_at TIMESTAMP WITH TIME ZONE NOT NULL,
    timestamp_semantics VARCHAR NOT NULL,
    ms_played BIGINT,
    source_type VARCHAR NOT NULL,
    content_key VARCHAR NOT NULL,
    occurrence INTEGER NOT NULL,
    import_batch_id VARCHAR,
    sync_run_id VARCHAR,
    reconciliation VARCHAR NOT NULL,
    media_type VARCHAR NOT NULL,
    platform VARCHAR,
    country VARCHAR,
    shuffle BOOLEAN,
    skipped BOOLEAN,
    offline BOOLEAN,
    reason_start VARCHAR,
    reason_end VARCHAR,
    episode_name VARCHAR,
    episode_show_name VARCHAR,
    context_type VARCHAR,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL,
    UNIQUE (provider_id, source_type, content_key, occurrence)
);

CREATE INDEX events_played_at ON listening_events (played_at);
CREATE INDEX events_source ON listening_events (source_type, reconciliation);
CREATE INDEX events_artist ON listening_events (artist_name);
CREATE INDEX events_track_uri ON listening_events (track_uri);

CREATE TABLE top_item_snapshots (
    id VARCHAR PRIMARY KEY,
    account_id VARCHAR,
    fetched_at TIMESTAMP WITH TIME ZONE NOT NULL,
    item_type VARCHAR NOT NULL,
    time_range VARCHAR NOT NULL,
    item_rank INTEGER NOT NULL,
    external_id VARCHAR,
    name VARCHAR NOT NULL,
    secondary_name VARCHAR,
    uri VARCHAR,
    UNIQUE (account_id, fetched_at, item_type, time_range, item_rank)
);

CREATE TABLE playlist_snapshots (
    id VARCHAR PRIMARY KEY,
    account_id VARCHAR,
    fetched_at TIMESTAMP WITH TIME ZONE NOT NULL,
    playlist_id VARCHAR NOT NULL,
    name VARCHAR NOT NULL,
    owner_name VARCHAR,
    item_count INTEGER,
    UNIQUE (account_id, fetched_at, playlist_id)
);

CREATE TABLE metadata_cache (
    cache_key VARCHAR PRIMARY KEY,
    kind VARCHAR NOT NULL,
    payload VARCHAR NOT NULL,
    fetched_at TIMESTAMP WITH TIME ZONE NOT NULL,
    expires_at TIMESTAMP WITH TIME ZONE NOT NULL
);
