"""Private temporary storage for tools that turn one upload into one download."""

import shutil
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path
from threading import Lock
from typing import Iterator

RETENTION_SECONDS = 15 * 60
TEMP_ROOT = Path(__file__).resolve().parents[2] / "tmp" / "requests"
_active_requests: set[Path] = set()
_active_lock = Lock()


def cleanup_stale_requests(now: float | None = None) -> None:
    if not TEMP_ROOT.exists():
        return
    current_time = time.time() if now is None else now
    for entry in TEMP_ROOT.iterdir():
        if not entry.is_dir() or entry.is_symlink():
            continue
        try:
            with _active_lock:
                active = entry in _active_requests
            if not active and current_time - entry.stat().st_mtime >= RETENTION_SECONDS:
                shutil.rmtree(entry)
        except OSError:  # Gone already, or still held by a program: the next request tries again.
            continue


@contextmanager
def request_directory() -> Iterator[Path]:
    TEMP_ROOT.mkdir(parents=True, exist_ok=True)
    request_path = Path(tempfile.mkdtemp(prefix="request-", dir=TEMP_ROOT))
    with _active_lock:
        _active_requests.add(request_path)
    try:
        yield request_path
    finally:
        _delete(request_path)
        with _active_lock:
            _active_requests.discard(request_path)


def _delete(folder: Path) -> None:
    for _ in range(50):  # Windows keeps a file of a program that was just ended for a moment.
        shutil.rmtree(folder, ignore_errors=True)
        if not folder.exists():
            return
        time.sleep(0.1)
    # What is still held then goes with the abandoned folders. A finished result must not fail because of it.
