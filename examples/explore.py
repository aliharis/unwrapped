"""Read a local Unwrapped library from Python.

Run `uv run unwrapped demo` first, then `uv run python examples/explore.py`.
"""

from unwrapped import Unwrapped

uw = Unwrapped()
summary = uw.stats()
print(summary.period_label)
print(summary.listening_time_ms)
for artist in uw.top_artists(limit=5):
    print(artist.rank, artist.artist_name, artist.listening_time_ms)
