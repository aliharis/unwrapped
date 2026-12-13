# Automating sync

`unwrapped sync` is safe to run from a scheduler. It refreshes the access token, skips plays it has already stored, and records a coverage gap when the recently-played window moved past the last cursor.

`unwrapped sync --watch --interval 15m` stays in the foreground, waits between runs, and stops on Ctrl-C. It is not a background service. Prefer a scheduler for an unattended machine.

Sync only sees what the Web API still has: about the last 50 plays, without durations. Your extended history import remains the record of listening time. Run sync often enough that 50 plays do not fill the gap, or accept the gap note.

Set `UNWRAPPED_HOME` if the scheduler does not share your interactive home. Set `UNWRAPPED_SPOTIFY_CLIENT_ID` if you would rather not rely on `config.toml`. If the job cannot open a keyring, set `UNWRAPPED_DISABLE_KEYRING=1` and keep `credentials.json` readable only by that user. Log in once in an interactive session before the first scheduled run.

## Cron

```cron
*/30 * * * * UNWRAPPED_HOME=/home/YOURNAME/.local/share/unwrapped /usr/local/bin/unwrapped sync >> /home/YOURNAME/.local/share/unwrapped/logs/sync.log 2>&1
```

Use absolute paths. Cron does not load your shell profile, and it may not expand `$HOME`. `unwrapped doctor` prints the resolved directory, and `which unwrapped` prints the executable.

## macOS launchd

A user agent, not a system daemon. Save it as `~/Library/LaunchAgents/local.unwrapped.sync.plist` and load it with `launchctl load`.

```xml
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key>
  <string>local.unwrapped.sync</string>
  <key>ProgramArguments</key>
  <array>
    <string>/opt/homebrew/bin/unwrapped</string>
    <string>sync</string>
  </array>
  <key>StartInterval</key>
  <integer>1800</integer>
  <key>EnvironmentVariables</key>
  <dict>
    <key>UNWRAPPED_HOME</key>
    <string>/Users/YOURNAME/Library/Application Support/unwrapped</string>
  </dict>
</dict>
</plist>
```

Use the path `which unwrapped` prints. launchd does not load your shell profile.

## Linux systemd user timer

`~/.config/systemd/user/unwrapped-sync.service`:

```ini
[Service]
Type=oneshot
Environment=UNWRAPPED_HOME=%h/.local/share/unwrapped
ExecStart=/usr/local/bin/unwrapped sync
```

`~/.config/systemd/user/unwrapped-sync.timer`:

```ini
[Timer]
OnUnitActiveSec=30min
Persistent=true

[Install]
WantedBy=timers.target
```

Then `systemctl --user enable --now unwrapped-sync.timer`.

## Windows Task Scheduler

Create a basic task that runs `unwrapped.exe sync` every 30 minutes whether or not you are logged on, only if the keyring or `credentials.json` is available to that account. Set the environment variable `UNWRAPPED_HOME` on the task to the folder `unwrapped config path` reports. Start in a directory the account can write to.

## GitHub Actions

Do not do this with a real export or a real refresh token.

A hosted runner is someone else's computer. A workflow that runs `unwrapped import` on your Spotify zip, or that stores `credentials.json` as a secret, copies personal listening data and a long-lived token into the CI provider. Logs, caches, and artifacts retain them. Unwrapped has no way to delete those copies.

The workflow in `.github/workflows/ci.yml` runs tests with synthetic data and `UNWRAPPED_DISABLE_KEYRING=1`. It does not call Spotify. That is the only automation this repository ships.

If you still want a scheduled sync, run it on a machine you control, using the examples above.
