"""T5 — the recalculation wrapper names every refusal and never fakes a result."""

from __future__ import annotations

import os
import subprocess
from collections.abc import Sequence
from pathlib import Path

import pytest
from openpyxl import Workbook, load_workbook

from cddw.report_composer import recalc
from cddw.report_composer.recalc import RecalcCode, RecalcError, find_binary, recalculate


def _completed(argv: Sequence[str], code: int, stdout: str = "", stderr: str = ""):
    return subprocess.CompletedProcess(list(argv), code, stdout, stderr)


class Runner:
    """A stand-in engine: answers --version and either writes, fails or hangs."""

    def __init__(
        self,
        *,
        code: int = 0,
        writes: bytes | None = None,
        timeout: bool = False,
    ) -> None:
        self.code = code
        self.writes = writes
        self.timeout = timeout
        self.calls: list[tuple[str, ...]] = []

    def __call__(self, argv: Sequence[str], limit: float):
        self.calls.append(tuple(argv))
        if "--version" in argv:
            return _completed(argv, 0, "LibreOffice 26.8.3.1 test\n")
        if self.timeout:
            raise subprocess.TimeoutExpired(list(argv), limit)
        if self.writes is not None:
            out_dir = Path(argv[argv.index("--outdir") + 1])
            source = Path(argv[-1])
            (out_dir / source.name).write_bytes(self.writes)
        return _completed(argv, self.code, stderr="" if self.code == 0 else "boom")


@pytest.fixture()
def workbook(tmp_path: Path) -> Path:
    path = tmp_path / "book.xlsx"
    book = Workbook()
    book.active["A1"] = 1
    book.save(path)
    return path


def test_no_binary_names_every_route(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.delenv("LIBREOFFICE_PATH", raising=False)
    monkeypatch.setenv("PROGRAMFILES", str(tmp_path / "empty"))
    monkeypatch.setattr(recalc.shutil, "which", lambda _: None)

    with pytest.raises(RecalcError) as caught:
        find_binary()

    assert caught.value.code is RecalcCode.NO_BINARY
    assert "LIBREOFFICE_PATH" in caught.value.detail


def test_override_must_exist(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("LIBREOFFICE_PATH", str(tmp_path / "missing" / "soffice.com"))

    with pytest.raises(RecalcError) as caught:
        find_binary()

    assert caught.value.code is RecalcCode.NO_BINARY
    assert str(tmp_path) in caught.value.detail


def test_override_wins(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    binary = tmp_path / "soffice.com"
    binary.write_bytes(b"stub")
    monkeypatch.setenv("LIBREOFFICE_PATH", str(binary))

    assert find_binary() == binary


def test_non_zero_exit_is_a_named_failure(workbook: Path, tmp_path: Path) -> None:
    runner = Runner(code=1)

    with pytest.raises(RecalcError) as caught:
        recalculate(workbook, tmp_path / "out", binary=tmp_path / "soffice", runner=runner)

    assert caught.value.code is RecalcCode.FAILED
    assert "exit 1" in caught.value.detail
    assert "boom" in caught.value.detail


def test_timeout_kills_the_run(workbook: Path, tmp_path: Path) -> None:
    runner = Runner(timeout=True)

    with pytest.raises(RecalcError) as caught:
        recalculate(
            workbook,
            tmp_path / "out",
            binary=tmp_path / "soffice",
            runner=runner,
            timeout=1,
        )

    assert caught.value.code is RecalcCode.TIMEOUT
    assert runner.calls[-1][0] == str(tmp_path / "soffice")
    assert "--headless" in runner.calls[-1]


def test_a_missing_output_is_a_failure(workbook: Path, tmp_path: Path) -> None:
    runner = Runner()

    with pytest.raises(RecalcError) as caught:
        recalculate(workbook, tmp_path / "out", binary=tmp_path / "soffice", runner=runner)

    assert caught.value.code is RecalcCode.NO_OUTPUT


def test_an_old_file_is_not_accepted_as_the_run(workbook: Path, tmp_path: Path) -> None:
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    stale = out_dir / workbook.name
    stale.write_bytes(b"old")
    old = 1_600_000_000
    os.utime(stale, (old, old))
    runner = Runner()

    with pytest.raises(RecalcError) as caught:
        recalculate(workbook, out_dir, binary=tmp_path / "soffice", runner=runner)

    assert caught.value.code is RecalcCode.STALE


def test_a_successful_run_reports_the_engine_and_hash(workbook: Path, tmp_path: Path) -> None:
    runner = Runner(writes=b"recalculated bytes")

    result = recalculate(workbook, tmp_path / "out", binary=tmp_path / "soffice", runner=runner)

    assert result.output.read_bytes() == b"recalculated bytes"
    assert result.version == "LibreOffice 26.8.3.1 test"
    assert result.exit_code == 0
    assert result.sha256 == recalc.hashlib.sha256(b"recalculated bytes").hexdigest()
    assert result.byte_size == len(b"recalculated bytes")
    assert "--convert-to" in result.command
    assert result.command[result.command.index("--convert-to") + 1] == "xlsx"
    assert result.command[-1] == str(workbook)


def test_the_real_binary_recalculates_a_two_cell_workbook(tmp_path: Path) -> None:
    try:
        binary = find_binary()
    except RecalcError:
        pytest.skip("LibreOffice is not installed")
    source = tmp_path / "two-cell.xlsx"
    book = Workbook()
    sheet = book.active
    sheet.title = "Market"
    sheet["A1"] = 100
    sheet["A2"] = 121
    sheet["B1"] = "=A1/A2"
    book.save(source)

    result = recalculate(source, tmp_path / "recalc", binary=binary)

    cached = load_workbook(result.output, data_only=True)["Market"]["B1"].value
    formula = load_workbook(result.output)["Market"]["B1"].value
    assert cached is not None
    assert abs(cached - 100 / 121) < 1e-12
    assert formula == "=A1/A2"
    assert result.version
