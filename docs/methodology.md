# How the numbers are calculated

Unwrapped does not estimate a play. If a source did not record a duration, the duration is null and the listening-time total ignores that row. Null is not zero, and it is not the length of the song.

## What counts as listening time

Only imported history rows with a numeric `ms_played` contribute milliseconds. Those rows have source type `extended_history` or `streaming_history` and reconciliation `primary`.

Spotify recently-played API rows have no duration. They are stored as `api_recently_played` / `api_only` and shown as unmeasured observations. They are excluded from listening time, qualified plays, and unique counts that are based on measured plays.

If an API row falls within 15 minutes of an imported row for the same track URI (or the same track name and artist when the URI is missing), it is marked `overlapping_api` and left out of the totals. The imported row remains. If the match is not safe, both rows remain and the API row still adds no time. Unwrapped does not silently merge them into one event.

Podcasts and audiobooks are stored and reported as their own totals. They are not music listening time.

## Qualified plays, skips, completion

A qualified play is an imported music row with `ms_played >= 30000`. Shorter measured plays still add to listening time and are counted as short plays.

Skip rate uses the `skipped` flag on imported rows where that flag is present. Rows without the flag are not treated as played-to-the-end.

Completion rate is calculated only for rows whose track URI has a `duration_ms` in the metadata cache. A row is complete when `ms_played` is at least 80% of that duration. Without cached duration, completion is null. Cache entries expire after 7 days and are removed on logout, so completion coverage can shrink after that.

## Artists, tracks, and albums

Listening time for a track with several artists is attributed entirely to the album artist stored in the export. It is not split across featured artists. API observations, which have no listening time, use the first artist in the API payload.

Tracks are grouped by the lowercased, trimmed track name plus artist name, not by Spotify URI. Reissues and compilations that share a title and artist add together. The URI shown is the one from the latest play in the group.

Albums are grouped by album name plus album artist.

Rankings default to listening time. `--by plays` ranks by qualified plays. Unmeasured API events are listed separately and do not decide the order when measured time exists.

## Time

Timestamps are stored in UTC. Calendar buckets use the time zone in the config (or `UNWRAPPED_TIMEZONE`).

A play belongs to the local day and the local hour of its end timestamp. Time is not split when a track crosses midnight. That matches Spotify's export, which records the end of the stream.

`--year`, `--month`, `--from`/`--to`, and `--last` are inclusive of the local start date and exclusive of the instant after the local end date. `--last 90d` includes today. `--last 1d` is today only. Filters cannot be combined. The default period is everything stored.

Days with no plays are omitted from daily series. Hours are always 00 through 23. An hour with no measured time is `0` when the period has measured plays. An hour that only has unmeasured API events stays null.

Older account-history files store `endTime` at minute precision with no zone. Those values are parsed as UTC (`end_assumed_utc`). Extended history `ts` is the stream end. API `played_at` is stored with semantics `played_at`.

Daylight-saving changes follow the IANA time zone. A local day can be 23 or 25 hours. The date filter still uses local midnights.

## Streaks, sessions, discovery

The longest streak is the longest run of consecutive local dates that contain at least one music event which is not an overlapping API row.

A session is a run of those events whose timestamps are at most 30 minutes apart. Session duration is the gap from the first timestamp to the last, plus `ms_played` of the first track when that value exists. A single event with no duration does not become a session length.

Discovery rate, for a bounded period, is the share of artists heard in the period whose first recorded play (across the whole database, not only the period) also falls inside the period. For all-time the rate is null, because every artist was first heard somewhere in that span. The counts of artists heard and artists discovered are still returned.

A rediscovery is a track played again after a gap of at least 180 days.

Artist concentration is the Herfindahl-Hirschman index of measured listening-time shares: the sum of squared shares, from 0 toward 1 as listening focuses on fewer artists. Top-10 share is the fraction of measured time held by the ten artists with the most time.

Favourite artist for a year is the artist with the most measured time in that calendar year, in the reporting time zone.

## Year over year

`--year` compares measured listening time with the previous calendar year. If the previous year has no measured time, the change ratio is null. Other period kinds do not invent a comparison.

## Genres, platforms, countries

Genres require artist metadata from the Web API, and only when Spotify sent a `genres` field (`genres_available`). An absent field is not an empty genre list. A measured play is counted toward every genre tag on that artist, so the shares can add up to more than 100%. Treat genre charts as incomplete whenever coverage is partial. The genre report includes how many artists in the period had tags.

Platform and country breakdowns use the values on the imported rows (`platform`, `conn_country`). They are omitted when the export did not include them. They are not inferred from the API.

## What Unwrapped will not do

- Fill gaps between syncs with estimated plays.
- Treat Spotify's short, medium, or long term top lists as play counts. Those snapshots are stored and shown separately.
- Describe a personality, a mood, or a score that is not a direct function of the rows above.
