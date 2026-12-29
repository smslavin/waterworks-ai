"""The script that moves automatic entries out of memory files (gh-143)."""

import importlib.util
import socket
from pathlib import Path

import pytest

_spec = importlib.util.spec_from_file_location(
    "_archive_memory",
    Path(__file__).parent.parent / "memory-mcp" / "archive_memory.py",
)
archive_memory = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(archive_memory)

AUTO_1 = (
    b"\n## 2026-08-01 10:00 UTC\nSession 0a1b2c3d: Fault Detected on UV_01. "
    b"Confidence 0.9. Key finding: lamp\n\n## Details\n- caf\xc3\xa9\n"
)
AUTO_2 = b"\n## 2026-08-03 10:00 UTC\nSession ffffffff: Anomaly Detected\n"
NOTE_1 = b"\n## 2026-08-02 10:00 UTC\nBearing noise.\r\n\nSession 0a1b2c3d: see log\n"
NOTE_2 = b"\n## 2026-08-04 10:00 UTC\nSession notes: pump swapped\n"


@pytest.fixture(autouse=True)
def stopped(monkeypatch):
    monkeypatch.setattr(archive_memory, "_memory_mcp_runs", lambda: False)


@pytest.fixture
def folder(tmp_path):
    folder = tmp_path / "specialist-memory"
    folder.mkdir()
    (folder / "intake.md").write_bytes(AUTO_1 + AUTO_2)
    (folder / "treatment.md").write_bytes(AUTO_1 + NOTE_1 + AUTO_2 + NOTE_2)
    (folder / "historian.md").write_bytes(b"Written by hand.\n" + NOTE_1)
    return folder


def _files(folder):
    return {
        str(p.relative_to(folder)): p.read_bytes()
        for p in folder.rglob("*")
        if p.is_file()
    }


def _apply(folder):
    return archive_memory.main(["--dir", str(folder), "--apply"])


def test_a_dry_run_changes_nothing(folder, capsys):
    before = _files(folder)
    assert archive_memory.main(["--dir", str(folder)]) == 0
    assert _files(folder) == before
    out = capsys.readouterr().out
    assert "treatment.md: 2 to archive, 2 to keep" in out
    assert "historian.md: 0 to archive, 2 to keep" in out


def test_operator_text_stays_and_automatic_entries_move(folder):
    before = _files(folder)
    assert _apply(folder) == 0
    after = _files(folder)
    assert b"".join(after["treatment.md"].split()) == b"".join(
        (NOTE_1 + NOTE_2).split()
    )
    assert after["historian.md"] == before["historian.md"]
    assert after["intake.md"].strip() == b""
    assert b"Bearing" not in after["archive/treatment.md"]
    # Every byte is in the file or in the archive.
    for name in ("intake.md", "treatment.md"):
        both = after[name] + after[f"archive/{name}"]
        assert sorted(both) == sorted(before[name])
    [backup] = folder.glob("before-archive-*")
    assert (backup / "treatment.md").read_bytes() == before["treatment.md"]


def test_a_second_run_moves_nothing(folder):
    _apply(folder)
    once = _files(folder)
    assert _apply(folder) == 0
    assert _files(folder) == once


def test_a_later_run_adds_to_the_archive(folder):
    _apply(folder)
    with open(folder / "intake.md", "ab") as f:
        f.write(AUTO_2)
    split = archive_memory.split((folder / "archive" / "intake.md").read_bytes())
    assert len(split[0]) == 2
    automatic, rest = archive_memory.split((folder / "intake.md").read_bytes())
    archive_memory._archive(folder / "intake.md", automatic, rest)
    split = archive_memory.split((folder / "archive" / "intake.md").read_bytes())
    assert len(split[0]) == 3


def test_a_file_stays_whole_if_the_archive_cannot_be_written(folder):
    before = (folder / "intake.md").read_bytes()
    (folder / "archive").write_text("in the way")
    with pytest.raises(OSError):
        _apply(folder)
    assert (folder / "intake.md").read_bytes() == before


def test_it_refuses_while_memory_mcp_runs(folder, monkeypatch, capsys):
    monkeypatch.undo()
    before = _files(folder)
    with socket.create_server(("127.0.0.1", 0)) as server:
        monkeypatch.setenv("MEMORY_MCP_PORT", str(server.getsockname()[1]))
        assert _apply(folder) == 1
    assert _files(folder) == before
    assert "Stop it first" in capsys.readouterr().err


def test_a_missing_folder_is_an_error(tmp_path):
    assert _apply(tmp_path / "nowhere") == 1
