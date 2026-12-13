# Import Spotify streaming history

Extended streaming history is the data Unwrapped is built around. It does not need a Spotify developer application. The Web API cannot replace it.

## Request the export

1. Open your Spotify account privacy page.
2. Request extended streaming history. Spotify says delivery can take up to 30 days.
3. Download the zip when it is ready.

The older "account data" download only covers about the past year. Unwrapped imports that too. Its timestamps are minute precision and have no time zone. Unwrapped stores them as UTC and labels the semantics `end_assumed_utc`. Overview notes mention this when those rows are in the period you are viewing.

Extended history uses an ISO `ts` timestamp, which Spotify documents as the end of the stream.

## Import

```bash
unwrapped import ~/Downloads/my_spotify_data.zip
unwrapped import ~/Downloads/Spotify\ Extended\ Streaming\ History/
unwrapped import ~/Downloads/Streaming_History_Audio_2024.json
```

A directory import reads every JSON file that looks like streaming history and skips unrelated JSON. A single file that is not streaming history is an error. A directory with no JSON files is an error.

Importing the same file again does nothing: the batch is identified by SHA-256. Two different files that contain the same plays do not double-count. Unwrapped keeps the highest number of identical plays seen in any one file, so a song you actually played twice stays at two, and a second download of the same export does not become four.

Each file is committed on its own. An interrupted import leaves earlier files in place and can be re-run.

## Fields that are kept

- Timestamp, track, album artist, album, and Spotify track URI.
- Milliseconds played.
- Platform, country, shuffle, skip, offline, and the start and end reasons when the file has them.
- Podcast episode and show names, and audiobook metadata, stored as their own media types.

## Fields that are dropped

These are not written to the database:

- `ip_addr` and `ip_addr_decrypted`
- `username`
- `user_agent` and `useragent`
- `offline_timestamp`
- `incognito_mode`

Treat the zip as untrusted. Unwrapped does not extract it onto disk. It rejects absolute paths, `..` members, more than 10,000 members, a member over 512 MB, an uncompressed total over 2 GB, and a compression ratio above 100:1 once a member is larger than 1 MB.

## After import

```bash
unwrapped stats
unwrapped artists --top 20
unwrapped report --all-time
```

`unwrapped demo` loads a sample history of real songs with made-up plays if you want to try the commands before your export arrives. The demo is not mixed into your file hashes in a way that invents plays: it is a normal import, and importing it twice does not inflate totals.
