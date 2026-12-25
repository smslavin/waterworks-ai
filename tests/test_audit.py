"""Tests for chat-ui/audit.py + audit_verify.py — hash-chain integrity and
AUDIT_KEY validation, fixing the gaps from the production-safety review:
plain (unkeyed) hashes, no seq check, rotation severing the chain, and
AUDIT_KEY misconfiguration silently downgrading to plaintext.

audit.py computes _KEY/MODE once at import and recovers _seq/_prev_hash from
LOG_PATH at import too, so every test reloads the module after pointing
AUDIT_LOG_PATH/AUDIT_KEY at a fresh scratch file — matching how a real
process only ever sees one configuration for its whole lifetime.
"""

import base64
import importlib
import os
import sys
from pathlib import Path

import pytest

root = Path(__file__).parent.parent
sys.path.insert(0, str(root / "chat-ui"))

import audit  # noqa: E402
import audit_verify  # noqa: E402

VALID_KEY = base64.b64encode(os.urandom(32)).decode()


def _reload_audit(monkeypatch, log_path, key=None, require_encryption=False):
    monkeypatch.setenv("AUDIT_LOG_PATH", str(log_path))
    if key is None:
        monkeypatch.delenv("AUDIT_KEY", raising=False)
    else:
        monkeypatch.setenv("AUDIT_KEY", key)
    monkeypatch.setenv("AUDIT_REQUIRE_ENCRYPTION", "1" if require_encryption else "0")
    return importlib.reload(audit)


@pytest.fixture()
def log_path(tmp_path):
    return tmp_path / "audit.jsonl"


def test_unset_key_is_plaintext_mode_with_a_warning(monkeypatch, log_path):
    with pytest.warns(UserWarning, match="plaintext"):
        mod = _reload_audit(monkeypatch, log_path)
    assert mod.MODE == "plaintext"
    assert mod._get_key() is None


def test_require_encryption_without_a_key_raises(monkeypatch, log_path):
    with pytest.raises(RuntimeError, match="AUDIT_REQUIRE_ENCRYPTION"):
        _reload_audit(monkeypatch, log_path, require_encryption=True)


def test_invalid_base64_key_raises(monkeypatch, log_path):
    with pytest.raises(RuntimeError, match="base64"):
        _reload_audit(monkeypatch, log_path, key="not-valid-base64!!!")


def test_wrong_length_key_raises(monkeypatch, log_path):
    short_key = base64.b64encode(os.urandom(16)).decode()
    with pytest.raises(RuntimeError, match="32 bytes"):
        _reload_audit(monkeypatch, log_path, key=short_key)


def test_valid_key_is_encrypted_mode(monkeypatch, log_path):
    mod = _reload_audit(monkeypatch, log_path, key=VALID_KEY)
    assert mod.MODE == "encrypted"


def test_log_and_read_round_trip_encrypted(monkeypatch, log_path):
    mod = _reload_audit(monkeypatch, log_path, key=VALID_KEY)
    mod.log("tool_call", tool="mqtt__read_tag", args={"topic": "x"})
    entries = mod.read_log()
    # First entry is audit.py's own "audit_log_opened" record from import.
    assert entries[-1]["event"] == "tool_call"
    assert entries[-1]["tool"] == "mqtt__read_tag"


def test_first_record_is_audit_log_opened_with_the_active_mode(monkeypatch, log_path):
    mod = _reload_audit(monkeypatch, log_path, key=VALID_KEY)
    entries = mod.read_log()
    assert entries[0]["event"] == "audit_log_opened"
    assert entries[0]["mode"] == "encrypted"


def test_verify_passes_on_an_untampered_log(monkeypatch, log_path):
    mod = _reload_audit(monkeypatch, log_path, key=VALID_KEY)
    for i in range(5):
        mod.log("tool_call", tool=f"tool_{i}")
    assert audit_verify.verify(str(log_path), base64.b64decode(VALID_KEY)) is True


def test_verify_fails_on_plaintext_default_sha256_mismatch_when_tampered(
    monkeypatch, log_path
):
    mod = _reload_audit(monkeypatch, log_path)  # plaintext mode
    for i in range(5):
        mod.log("tool_call", tool=f"tool_{i}")

    lines = log_path.read_text().splitlines()
    target = next(i for i, line in enumerate(lines) if '"tool_2"' in line)
    lines[target] = lines[target].replace('"tool_2"', '"tampered"')
    log_path.write_text("\n".join(lines) + "\n")

    assert audit_verify.verify(str(log_path), None) is False


def test_verify_fails_on_a_middle_record_deleted_even_with_seq_preserved(
    monkeypatch, log_path
):
    """Simulates the 'lazy tamperer' who filters out an unwanted line without
    re-chaining or renumbering seq afterward — seq gap catches it even where
    a naive editor might otherwise think just removing the line is enough."""
    mod = _reload_audit(monkeypatch, log_path, key=VALID_KEY)
    for i in range(5):
        mod.log("tool_call", tool=f"tool_{i}")

    lines = log_path.read_text().splitlines()
    del lines[2]  # drop one record from the middle, chain now also breaks
    log_path.write_text("\n".join(lines) + "\n")

    assert audit_verify.verify(str(log_path), base64.b64decode(VALID_KEY)) is False


def test_rotation_seeds_new_log_with_archives_final_hash(monkeypatch, log_path):
    mod = _reload_audit(monkeypatch, log_path, key=VALID_KEY)
    mod.log("tool_call", tool="before_rotation")
    archive_path = mod.rotate_log()

    mod.log("tool_call", tool="after_rotation")

    key = base64.b64decode(VALID_KEY)
    # The new log alone: record 1 (log_rotated) has a non-empty prev even
    # though nothing in this file can verify it — that's the point, it's
    # detectably a continuation, not indistinguishable from a fresh log.
    entries = mod.read_log()
    assert entries[0]["event"] == "log_rotated"
    assert entries[0]["prev"] != ""

    # Verified against its archive, the chain is intact end to end.
    assert audit_verify.verify(str(log_path), key, prev_file=archive_path) is True
    # Verified without the archive, still internally consistent — no false
    # CHAIN BROKEN — verify() only notes record 1 continues from elsewhere.
    assert audit_verify.verify(str(log_path), key) is True


def test_rotation_does_not_let_new_log_pass_as_a_fresh_complete_history(
    monkeypatch, log_path
):
    """A rotated log's record 1 always carries a non-empty prev — the
    original bug this replaces let POST /api/audit/clear produce a new log
    indistinguishable from a legitimate from-scratch log."""
    mod = _reload_audit(monkeypatch, log_path, key=VALID_KEY)
    mod.log("tool_call", tool="before_rotation")
    mod.rotate_log()
    mod.log("tool_call", tool="after_rotation")

    entries = mod.read_log()
    assert entries[0]["prev"] != ""


# ── Size rotation and tail reads (gh-114) ─────────────────────────────────────


def _with_limit(monkeypatch, log_path, max_bytes, key=VALID_KEY):
    monkeypatch.setenv("AUDIT_MAX_BYTES", str(max_bytes))
    return _reload_audit(monkeypatch, log_path, key=key)


def _files_in_order(log_path):
    """Every file of the log, oldest first, following each archived link."""
    files = [log_path]
    while True:
        line = files[0].read_text().splitlines()[0]
        first = audit._decode_entry(line)
        if first["event"] != "log_rotated":
            return files
        files.insert(0, Path(first["archived"]))


@pytest.mark.parametrize("key", [VALID_KEY, None])
def test_rotates_at_the_size_limit_and_the_chain_verifies(monkeypatch, log_path, key):
    mod = _with_limit(monkeypatch, log_path, 2_000, key)
    # Several rotations land in the same second, so this also covers archive
    # names colliding.
    for i in range(60):
        mod.log("tool_call", n=i)

    files = _files_in_order(log_path)
    assert len(files) > 3
    raw_key = base64.b64decode(key) if key else None
    for prev, current in zip([None, *files], files):
        assert audit_verify.verify(
            str(current), raw_key, prev_file=str(prev) if prev else None
        )
    records = [
        mod._decode_entry(line) for f in files for line in f.read_text().splitlines()
    ]
    assert [r["n"] for r in records if r["event"] == "tool_call"] == list(range(60))
    assert {r["trigger"] for r in records if r["event"] == "log_rotated"} == {"size"}


def test_zero_turns_size_rotation_off(monkeypatch, log_path):
    mod = _with_limit(monkeypatch, log_path, 0)
    for i in range(50):
        mod.log("tool_call", n=i)
    assert list(log_path.parent.iterdir()) == [log_path]


@pytest.mark.parametrize("bad", ["50MB", "-1", "1.5"])
def test_invalid_size_limit_raises(monkeypatch, log_path, bad):
    with pytest.raises(RuntimeError, match="AUDIT_MAX_BYTES"):
        _with_limit(monkeypatch, log_path, bad)


def test_read_log_continues_past_a_size_rotation(monkeypatch, log_path):
    mod = _with_limit(monkeypatch, log_path, 2_000)
    for i in range(60):
        mod.log("tool_call", n=i)
    entries = mod.read_log(limit=40)
    assert len(entries) == 40
    seen = [e["n"] for e in entries if e["event"] == "tool_call"]
    assert seen == list(range(60 - len(seen), 60))


def test_read_log_stops_at_an_operators_clear(monkeypatch, log_path):
    mod = _reload_audit(monkeypatch, log_path, key=VALID_KEY)
    mod.log("tool_call", tool="before")
    mod.rotate_log()
    mod.log("tool_call", tool="after")
    entries = mod.read_log()
    assert [e["event"] for e in entries] == ["log_rotated", "tool_call"]
    assert entries[0]["trigger"] == "operator"


def test_failed_rotation_still_writes_the_record(monkeypatch, log_path):
    mod = _with_limit(monkeypatch, log_path, 300)

    def refuse(self, target):
        raise PermissionError("read-only directory")

    monkeypatch.setattr(Path, "rename", refuse)
    with pytest.warns(UserWarning, match="rotation failed"):
        for i in range(5):
            mod.log("tool_call", n=i)
    assert [e["n"] for e in mod.read_log() if e["event"] == "tool_call"] == [
        0,
        1,
        2,
        3,
        4,
    ]
    assert audit_verify.verify(str(log_path), base64.b64decode(VALID_KEY))


def test_restart_recovers_seq_and_chain_from_the_tail(monkeypatch, log_path):
    mod = _reload_audit(monkeypatch, log_path, key=VALID_KEY)
    for i in range(20):
        mod.log("tool_result", result="x" * 10_000)
    mod = _reload_audit(monkeypatch, log_path, key=VALID_KEY)
    assert mod.read_log()[-1]["seq"] == 22
    assert audit_verify.verify(str(log_path), base64.b64decode(VALID_KEY))


def test_tail_read_is_bounded_on_a_large_file(monkeypatch, log_path):
    mod = _reload_audit(monkeypatch, log_path, key=VALID_KEY)
    line = b"x" * 999 + b"\n"
    log_path.write_bytes(line * 20_000)

    read = 0
    real_open = open

    def counting_open(*args, **kwargs):
        f = real_open(*args, **kwargs)
        inner = f.read

        class Counting:
            def __enter__(self):
                return self

            def __exit__(self, *exc):
                f.close()

            def seek(self, *a):
                return f.seek(*a)

            def read(self, *a):
                nonlocal read
                data = inner(*a)
                read += len(data)
                return data

        return Counting()

    monkeypatch.setattr(mod, "open", counting_open, raising=False)
    assert len(mod._tail_lines(log_path, 1)) == 1
    assert read <= mod._TAIL_BLOCK
    read = 0
    assert len(mod._tail_lines(log_path, 500)) == 500
    assert read <= 500 * 1000 + 2 * mod._TAIL_BLOCK


@pytest.mark.parametrize("limit", [1, 2, 3, 4, 10])
@pytest.mark.parametrize("block", [1, 3, 7, 64, 100_000])
def test_tail_lines_match_a_full_read(monkeypatch, tmp_path, limit, block):
    """Lines longer than a block, characters split across blocks, blank
    lines, and a missing final newline."""
    mod = _reload_audit(monkeypatch, tmp_path / "audit.jsonl", key=VALID_KEY)
    monkeypatch.setattr(mod, "_TAIL_BLOCK", block)
    for text in (
        "",
        "\n\n",
        "one",
        "é→é\n\nlong " + "ü" * 90 + "\n\nlast\n",
        "a\nb\nc",
    ):
        path = tmp_path / "lines"
        path.write_text(text, encoding="utf-8")
        expected = [l.strip() for l in text.split("\n") if l.strip()][-limit:]
        assert mod._tail_lines(path, limit) == expected
