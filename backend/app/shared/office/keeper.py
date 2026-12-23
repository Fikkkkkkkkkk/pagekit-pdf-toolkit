"""Runs a program and ends it, with everything it started, once this one's input closes.

PageKit starts LibreOffice through this file, so LibreOffice also ends when the server is stopped or crashes.
"""

import os
import signal
import subprocess
import sys
from threading import Thread

WINDOWS = os.name == "nt"


def main() -> None:
    process = subprocess.Popen(sys.argv[1:], stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL,  # What it says goes where this one's does.
                               **({"creationflags": subprocess.CREATE_NO_WINDOW} if WINDOWS else {"start_new_session": True}))

    def end_with_input() -> None:
        sys.stdin.buffer.read()
        if process.poll() is not None:
            return
        if WINDOWS:
            subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"], capture_output=True, check=False, creationflags=subprocess.CREATE_NO_WINDOW)
        else:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass

    Thread(target=end_with_input, daemon=True).start()
    process.wait()
    os._exit(0)  # The thread above may still be reading.


if __name__ == "__main__":
    main()
