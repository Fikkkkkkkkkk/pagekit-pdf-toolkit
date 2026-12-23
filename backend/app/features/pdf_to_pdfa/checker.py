"""veraPDF, a separate program that checks a file against every PDF/A rule."""

import json
import shutil
import subprocess
import os
import sys
import time
from pathlib import Path

from ...shared.office.office import KEEPER
from ..pdf_to_word.validation import WordConversionError

FOLDER = Path(__file__).resolve().parents[3] / "verapdf"
TIMEOUT_SECONDS = 120


def find_checker() -> list[str] | None:
    java, jars = shutil.which("java"), sorted(FOLDER.rglob("cli-*.jar"))
    return [java, "-Xmx1g", "-cp", str(jars[-1]), "org.verapdf.apps.GreenfieldCliWrapper"] if java and jars else None


def broken_rules(program: list[str], file: Path, check) -> list[str]:
    """The rules the file breaks, such as "6.2.11.4.1". An empty list means it is valid PDF/A-2b. `check` stops the work by raising an error."""
    report, end = file.with_suffix(".json"), time.monotonic() + TIMEOUT_SECONDS
    with report.open("wb") as output:
        process = subprocess.Popen(
            [sys.executable, "-I", str(KEEPER), *program, "--format", "json", "--flavour", "2b", "--maxfailuresdisplayed", "1", "--loglevel", "0", str(file)],
            stdin=subprocess.PIPE, stdout=output, stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
        try:
            while process.poll() is None:
                check()
                if time.monotonic() > end:
                    raise WordConversionError("Checking this PDF took too long. Split it into smaller files and try again.")
                time.sleep(0.05)
        finally:
            process.stdin.close()
            process.wait()
    try:
        results = json.loads(report.read_text(encoding="utf-8"))["report"]["jobs"][0]["validationResult"]
        result = results[0] if isinstance(results, list) else results
        if result["compliant"] is True:
            return []
        return [rule["clause"] for rule in result["details"]["ruleSummaries"] if rule.get("ruleStatus", "FAILED") == "FAILED"] or ["unknown"]
    except (OSError, ValueError, KeyError, IndexError, TypeError) as exc:
        raise WordConversionError("This PDF could not be checked, so PageKit cannot promise that it is PDF/A. Try Repair PDF first.") from exc
