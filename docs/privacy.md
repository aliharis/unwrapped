# Privacy

Unwrapped runs on your computer. Listening history is written to a DuckDB file in the application home. There is no account, no telemetry, and no Unwrapped-operated server.

Unwrapped is an independent project. It is not affiliated with, endorsed by, or supported by Spotify.

## Two kinds of data

**Extended streaming history** (and the older account streaming history) is a copy you requested from Spotify under your account privacy tools. Unwrapped keeps those rows until you delete them with `unwrapped data reset --yes`. Logout does not delete them.

**Web API data** is Spotify personal data obtained through the API: profile id, recently played tracks, top-item snapshots, playlist names, and temporary metadata. Spotify's developer terms require that data to be deleted when you disconnect. `unwrapped auth logout` deletes the tokens and those rows, including the metadata cache and sync history. `unwrapped data forget-api` deletes the rows and leaves the tokens stored.

The metadata cache lives for 7 days and is not a catalogue. Unwrapped does not download Spotify's track corpus, and it does not call audio features, recommendations, or popularity.

## What is not stored

Imports drop IP addresses, usernames, user-agent strings, offline timestamps, and the incognito flag. Tokens and client secrets are never written to `config.toml` or the database. The client ID in `config.toml` identifies your developer application. It is not a listening credential.

Exports contain listening records and a metadata sidecar (schema version, time range, time zone, limitations). They do not contain tokens.

## Reports

HTML reports escape track, artist, and album names. They work offline: charts are inlined, and the page does not load fonts, scripts, or images from the network. A report is still personal listening data. The page says so. Do not publish it unless you intend to share that history.

## Sharing a machine

The database is a normal file in your user data directory (`UNWRAPPED_HOME` if set). Anyone who can read your user account can read it. The keyring entry is protected by the operating system. The fallback `credentials.json` is mode `0600` on POSIX. Prefer the keyring.

## Cloud automation

A GitHub Actions workflow, or any other hosted runner, that imports your history or stores your refresh token puts personal data on that host. See [automation.md](automation.md). The supported place to run sync is your own machine.
