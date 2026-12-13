# Spotify authentication

The Web API is optional. Importing extended streaming history does not need a client ID. Create an application only if you want recently played tracks, Spotify's own top lists, or playlist names.

Unwrapped is not affiliated with Spotify. You use your own developer application.

## Create the application

1. Open the [Spotify developer dashboard](https://developer.spotify.com/dashboard) and create an app.
2. Keep it a public client. Unwrapped has nowhere to put a client secret, and PKCE does not use one.
3. Add this redirect URI exactly:

   `http://127.0.0.1:8765/callback`

   If you change the port, set the same URI in the dashboard and in Unwrapped. It must be `http` (not `https`) on `127.0.0.1` or `localhost`, with a port, and with no query string or fragment.
4. Copy the client ID. It is 32 letters and digits.

Spotify's Personal tier (what used to be called development mode) allows one client ID and a small number of allowlisted Premium users. Unwrapped does not ship a shared client ID, so each person uses their own app.

## Configure Unwrapped

```bash
unwrapped init
unwrapped config set spotify.client_id YOUR_CLIENT_ID
unwrapped auth login
```

`auth login` starts a loopback server, opens a browser, checks the OAuth `state` parameter, and exchanges the code with PKCE. For a machine without a browser, run the login where a browser can reach `127.0.0.1`.

You can set the client ID with `UNWRAPPED_SPOTIFY_CLIENT_ID` instead of the config file. Environment variables override `config.toml`.

## Where tokens live

Tokens are stored in the operating-system keyring under the Unwrapped service name. They are not written to `config.toml` or to `unwrapped.duckdb`, and commands do not print them.

If the keyring is unavailable (common in headless CI and some SSH sessions), set:

```bash
export UNWRAPPED_DISABLE_KEYRING=1
```

Unwrapped then writes `credentials.json` in the Unwrapped home. On macOS and Linux that file is created with mode `0600`. Do not commit it. `unwrapped auth logout` deletes it.

## Scopes

Unwrapped requests only:

- `user-read-private` (profile id and display name)
- `user-read-recently-played`
- `user-top-read`
- `playlist-read-private`

## Refresh, status, logout

Access tokens are refreshed when they expire. `unwrapped auth status` reports whether a token is stored and when it expires. It does not print the token.

`unwrapped auth logout` deletes the tokens and the local rows that came from the API: recently played events, top-item snapshots, playlist snapshots, the metadata cache, sync runs, and the API account. Imported extended history is kept. Spotify's developer terms require API personal data to be removed after you disconnect. Logout does that on this machine.

`unwrapped data forget-api` deletes the same API rows and leaves the tokens in place. `unwrapped data reset --yes` deletes the whole database, including imported history. A non-interactive shell must pass `--yes`.

## What the API will not return

Recently played is about the last 50 tracks and has no playback duration. Top artists and tracks are Spotify's rankings for `short_term`, `medium_term`, and `long_term`, not play counts. Profile email, country, and product type are no longer part of the user object. Audio features, audio analysis, recommendations, and popularity are not available to new applications, and Unwrapped does not call them. Genres appear only when Spotify includes a `genres` field.

See [privacy.md](privacy.md) for what is deleted, and [methodology.md](methodology.md) for how API rows affect statistics.
