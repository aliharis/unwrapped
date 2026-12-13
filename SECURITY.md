# Security

Unwrapped stores personal listening history on the machine where it runs. It does not upload that history to an Unwrapped service. There is no Unwrapped service.

## Reporting a vulnerability

If you believe you have found a security issue, open a private security advisory on the repository host if that feature is available, or contact the maintainers privately. Please do not file a public issue that includes tokens, export files, or a working exploit against a local credential store.

Include the Unwrapped version (`unwrapped --version`), the operating system, and enough detail to reproduce the problem. Give the maintainers time to ship a fix before disclosing it publicly.

## What is in scope

- Zip and path handling while importing untrusted Spotify exports (path traversal, oversized archives, compression bombs).
- Token exposure in logs, errors, the database, `config.toml`, or process listings.
- Credential file permissions when the keyring is disabled.
- HTML injection in generated reports through track, artist, or album names.
- CSV formula injection in exports.
- OAuth state and redirect validation.

## What is expected behaviour

- Listening history in the local DuckDB file is readable by the user who imported it. Protect that file the way you protect other personal data.
- `credentials.json` is created only when `UNWRAPPED_DISABLE_KEYRING=1`. On POSIX it is mode `0600`. Anyone who can read that file can use the refresh token until you run `unwrapped auth logout`.
- The OAuth redirect is a local HTTP callback. It accepts only loopback hosts. Do not point it at a public URL.
- Reports and exports contain the listening data you imported. Treat shared copies as personal data.

## Out of scope

- Spotify's own account, API, or export pipeline.
- Compromise of the operating-system keyring.
- A person who already has access to your user account and home directory.
