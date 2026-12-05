"""P4-06 — recalculate a workbook with the headless LibreOffice engine.

The binary is found from ``LIBREOFFICE_PATH`` first, then the default Windows
install folder, then ``soffice`` on ``PATH``. It is run in headless mode with a
private user profile so a desktop LibreOffice instance is never touched, and
its single output file is converted back to XLSX with the user's formulas
recalculated. Every refusal names its cause; a silent fallback to the
unrecalculated file is the one outcome this module forbids.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import tempfile
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

WINDOWS_PROGRAM = Path("LibreOffice") / "program" / "soffice.com"
VERSION_TIMEOUT = 30.0
CONVERT_TIMEOUT = 120.0


class RecalcCode(StrEnum):
    NO_BINARY = "no_binary"
    FAILED = "failed"
    TIMEOUT = "timeout"
    NO_OUTPUT = "no_output"
    STALE = "stale"


class RecalcError(RuntimeError):
    """The workbook was not recalculated, and the reason is named."""

    def __init__(self, code: RecalcCode, detail: str) -> None:
        super().__init__(f"{code.value}: {detail}")
        self.code = code
        self.detail = detail


@dataclass(frozen=True)
class RecalcResult:
    source: Path
    output: Path
    binary: Path
    version: str
    command: tuple[str, ...]
    exit_code: int
    elapsed_seconds: float
    sha256: str
    byte_size: int
    stdout: str
    stderr: str


Runner = Callable[[Sequence[str], float], subprocess.CompletedProcess[str]]


def find_binary() -> Path:
    """The LibreOffice executable, or ``RecalcError`` naming every place tried."""
    override = os.environ.get("LIBREOFFICE_PATH")
    if override:
        path = Path(override)
        if path.is_file():
            return path
        raise RecalcError(RecalcCode.NO_BINARY, f"LIBREOFFICE_PATH is not a file: {path}")
    program_files = os.environ.get("PROGRAMFILES")
    if program_files:
        path = Path(program_files) / WINDOWS_PROGRAM
        if path.is_file():
            return path
    on_path = shutil.which("soffice")
    if on_path is not None:
        return Path(on_path)
    raise RecalcError(
        RecalcCode.NO_BINARY,
        "no LibreOffice: set LIBREOFFICE_PATH, install it under %PROGRAMFILES%, "
        "or put soffice on PATH",
    )


def _run(
    argv: Sequence[str],
    timeout: float,
    runner: Runner,
) -> subprocess.CompletedProcess[str]:
    try:
        return runner(argv, timeout)
    except subprocess.TimeoutExpired as error:
        raise RecalcError(
            RecalcCode.TIMEOUT,
            f"{argv[0]} did not finish within {timeout:g}s",
        ) from error


def _version(binary: Path, runner: Runner) -> str:
    result = _run([str(binary), "--version"], VERSION_TIMEOUT, runner)
    text = (result.stdout or result.stderr or "").strip()
    if result.returncode != 0:
        return f"unknown (version probe exited {result.returncode})"
    return text.splitlines()[0] if text else f"unknown (no version text, exit {result.returncode})"


def recalculate(
    workbook: Path,
    out_dir: Path,
    *,
    binary: Path | None = None,
    runner: Runner | None = None,
    timeout: float = CONVERT_TIMEOUT,
) -> RecalcResult:
    """Convert ``workbook`` to a recalculated XLSX under ``out_dir``.

    The output keeps the input's name. A file left by an earlier run is only
    accepted when this run replaced it; an output that predates the run is a
    stale-result refusal, not a success.
    """
    if not workbook.is_file():
        raise RecalcError(RecalcCode.FAILED, f"no workbook at {workbook}")
    out_dir.mkdir(parents=True, exist_ok=True)
    output = out_dir / workbook.name
    previous = (
        (output.stat().st_mtime, hashlib.sha256(output.read_bytes()).hexdigest())
        if output.exists()
        else None
    )
    runner = runner or (
        lambda argv, limit: subprocess.run(
            list(argv), capture_output=True, text=True, timeout=limit, check=False
        )
    )
    engine = binary or find_binary()
    version = _version(engine, runner)
    started = time.monotonic()
    profile = tempfile.mkdtemp(prefix="cddw-lo-")
    command = [
        str(engine),
        "--headless",
        "--norestore",
        f"-env:UserInstallation={Path(profile).as_uri()}",
        "--convert-to",
        "xlsx",
        "--outdir",
        str(out_dir),
        str(workbook),
    ]
    try:
        result = _run(command, timeout, runner)
    finally:
        shutil.rmtree(profile, ignore_errors=True)
    elapsed = time.monotonic() - started
    if result.returncode != 0:
        raise RecalcError(
            RecalcCode.FAILED,
            f"exit {result.returncode}: {(result.stderr or result.stdout).strip()[-400:]}",
        )
    if not output.is_file():
        raise RecalcError(RecalcCode.NO_OUTPUT, f"{engine.name} wrote no {output.name}")
    digest = hashlib.sha256(output.read_bytes()).hexdigest()
    if previous is not None and output.stat().st_mtime <= previous[0] and digest == previous[1]:
        raise RecalcError(
            RecalcCode.STALE,
            f"{output.name} is byte-identical to the file it replaced",
        )
    return RecalcResult(
        source=workbook,
        output=output,
        binary=engine,
        version=version,
        command=tuple(command),
        exit_code=result.returncode,
        elapsed_seconds=elapsed,
        sha256=digest,
        byte_size=output.stat().st_size,
        stdout=(result.stdout or "").strip(),
        stderr=(result.stderr or "").strip(),
    )

# Recalculation engine with cycle detection
MAX_RECURSION_DEPTH = 20
