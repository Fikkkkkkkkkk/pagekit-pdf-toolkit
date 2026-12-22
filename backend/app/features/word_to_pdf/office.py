"""LibreOffice, opened ahead for the next document and used for only one."""

import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from secrets import token_hex
from threading import Event, Lock, Thread

from .storage import request_directory

IDLE_SECONDS = 5 * 60
KEEPER = Path(__file__).with_name("keeper.py")
PLACES = (r"C:\Program Files\LibreOffice\program\soffice.exe", "/usr/bin/soffice", "/usr/lib/libreoffice/program/soffice", "/Applications/LibreOffice.app/Contents/MacOS/soffice")

# A profile of its own for every document: several can run at once, and nothing of one is left for the next.
SETTINGS = """<?xml version="1.0" encoding="UTF-8"?>
<oor:items xmlns:oor="http://openoffice.org/2001/registry" xmlns:xs="http://www.w3.org/2001/XMLSchema" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">
<item oor:path="/org.openoffice.Office.Common/Security/Scripting"><prop oor:name="DisableMacrosExecution" oor:op="fuse"><value>true</value></prop></item>
<item oor:path="/org.openoffice.Office.Common/Security/Scripting"><prop oor:name="MacroSecurityLevel" oor:op="fuse"><value>3</value></prop></item>
<item oor:path="/org.openoffice.Office.Common/Security/Scripting"><prop oor:name="DisableActiveContent" oor:op="fuse"><value>true</value></prop></item>
<item oor:path="/org.openoffice.Office.Common/Security/Scripting"><prop oor:name="BlockUntrustedRefererLinks" oor:op="fuse"><value>true</value></prop></item>
<item oor:path="/org.openoffice.Office.Writer/Content/Update"><prop oor:name="Link" oor:op="fuse"><value>0</value></prop></item>
</oor:items>
"""


def find_office() -> str | None:
    return shutil.which("soffice") or next((place for place in PLACES if os.path.isfile(place)), None)


class Office:
    """One LibreOffice in a private folder. It closes after its document, when nobody needs it, or with the server."""

    def __init__(self, program: str):
        self.program = program
        self.expires = time.monotonic() + IDLE_SECONDS
        self.ready = Event()  # It takes a document; if it is still opening, it converts it right after.
        self.ending = Event()
        self.thread = Thread(target=self._live, daemon=True)
        self.thread.start()

    def _start(self, folder: Path, *options: str) -> subprocess.Popen:
        return subprocess.Popen(
            [sys.executable, "-I", str(KEEPER), self.program, f"-env:UserInstallation={self.profile.as_uri()}", "--headless", "--norestore", "--nologo", *options],
            stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, cwd=folder,
            env={**os.environ, "TMP": str(folder), "TEMP": str(folder), "TMPDIR": str(folder)},
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)

    def _live(self) -> None:
        with request_directory() as folder:
            self.profile = folder / "profile"
            (self.profile / "user").mkdir(parents=True)
            (self.profile / "user" / "registrymodifications.xcu").write_text(SETTINGS, encoding="utf-8")
            # Without a door to listen at, it would close again by itself. Nothing uses the door, so its name is random.
            process = self._start(folder, f"--accept=pipe,name=pagekit{token_hex(16)};urp;")
            try:
                while not self.ending.wait(0.05 if not self.ready.is_set() else 0.5) and process.poll() is None:
                    if (self.profile / ".lock").exists():
                        self.ready.set()
                    os.utime(folder)  # Still in use: another server process must not clear it away as abandoned.
                    _forget(self, only_if_expired=True)
            finally:
                _forget(self)
                self.ending.set()
                process.stdin.close()
                process.wait()
                self._delete(folder)

    @staticmethod
    def _delete(folder: Path) -> None:
        for _ in range(50):  # Windows keeps a file of a program that was just ended for a moment.
            shutil.rmtree(folder, ignore_errors=True)
            if not folder.exists():
                return
            time.sleep(0.1)

    def convert(self, source: Path, directory: Path, check) -> None:
        """Write the PDF beside the document. `check` is called all the time and stops the work by raising an error."""
        while not self.ready.wait(0.05) and not self.ending.is_set():
            check()
        if self.ending.is_set():
            return
        # A second LibreOffice with the same profile only hands the document to the open one, and ends when the PDF is there.
        process = self._start(directory, "--convert-to", "pdf:writer_pdf_Export", "--outdir", str(directory), str(source))
        try:
            while process.poll() is None:
                check()
                time.sleep(0.05)
        finally:
            process.stdin.close()
            process.wait()

    def close(self) -> None:
        self.ending.set()
        self.thread.join()


_spare: Office | None = None
_lock = Lock()


def _forget(office: Office, only_if_expired: bool = False) -> None:
    global _spare
    with _lock:
        if _spare is office and (not only_if_expired or time.monotonic() > office.expires):
            _spare = None
            office.ending.set()


def prepare() -> None:
    """Have a LibreOffice open for the next document. It closes when nobody asks again for a while."""
    global _spare
    program = find_office()
    with _lock:
        if _spare:
            _spare.expires = time.monotonic() + IDLE_SECONDS
        elif program:
            _spare = Office(program)


def take(program: str) -> Office:
    global _spare
    with _lock:
        office, _spare = _spare, None
    return office or Office(program)


def close_spare() -> None:
    with _lock:
        office = _spare
    if office:
        office.close()
