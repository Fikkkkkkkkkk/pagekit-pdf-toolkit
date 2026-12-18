# Shared backend code

Add utilities here only when multiple implemented features need them.

- `progress.py`: the progress reporter used by every available tool. It provides the progress blueprint, per-request progress records that expire after 15 minutes, and the `ProgressCancelled` signal that stops processing when the client cancels.
