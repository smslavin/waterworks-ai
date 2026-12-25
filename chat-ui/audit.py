"""Per-turn audit log — encrypted, hash-chained, append-only.

Chain integrity: each line's `prev` is an HMAC-SHA256 of the previous line
under AUDIT_KEY (not a plain hash — a plain hash lets anyone who can write
the file recompute the chain after editing it; the HMAC requires the key).
`seq` must increase by exactly 1 record to record; audit_verify.py checks
both. rotate_log() seeds the new file's first record with the archive's
final hash, so the chain spans the rotation instead of restarting blind.

Size: log() rotates by itself once the file reaches AUDIT_MAX_BYTES, and
nothing here reads the whole file, so cost doesn't grow with it (gh-114).

AUDIT_KEY: unset is allowed (plaintext, dev mode) and logs a WARNING. Set
but invalid (bad base64, wrong decoded length, or the `cryptography`
package missing) raises at import — a misconfigured key must never
silently downgrade to plaintext. Set AUDIT_REQUIRE_ENCRYPTION=1 to refuse
to start at all without a valid key.
"""

import base64
import hashlib
import hmac
import json
import os
import threading
import warnings
from datetime import datetime, timezone
from pathlib import Path

try:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    _CRYPTO_AVAILABLE = True
except ImportError:
    _CRYPTO_AVAILABLE = False

LOG_PATH = Path(os.environ.get("AUDIT_LOG_PATH", Path(__file__).parent / "audit.jsonl"))
_REQUIRE_ENCRYPTION = os.environ.get("AUDIT_REQUIRE_ENCRYPTION", "0") == "1"
_DEFAULT_MAX_BYTES = 50_000_000
_TAIL_BLOCK = 64 * 1024
_lock = threading.Lock()
_seq = 0
_prev_hash = ""  # HMAC-SHA256 hex (keyed) or SHA-256 hex (unkeyed) of last written line


def _load_key() -> bytes | None:
    raw = os.environ.get("AUDIT_KEY", "")
    if not raw:
        if _REQUIRE_ENCRYPTION:
            raise RuntimeError(
                "AUDIT_REQUIRE_ENCRYPTION=1 but AUDIT_KEY is unset. Set a valid "
                "base64-encoded 32-byte AUDIT_KEY or unset AUDIT_REQUIRE_ENCRYPTION."
            )
        warnings.warn(
            "AUDIT_KEY unset — audit log will be written in plaintext "
            "(dev mode only; set AUDIT_KEY in production).",
            stacklevel=1,
        )
        return None
    if not _CRYPTO_AVAILABLE:
        raise RuntimeError(
            "AUDIT_KEY is set but the 'cryptography' package is not installed — "
            "refusing to silently fall back to plaintext. Install cryptography "
            "or unset AUDIT_KEY."
        )
    try:
        key = base64.b64decode(raw, validate=True)
    except Exception as exc:
        raise RuntimeError(f"AUDIT_KEY is not valid base64: {exc}") from exc
    if len(key) != 32:
        raise RuntimeError(
            f"AUDIT_KEY must decode to exactly 32 bytes, got {len(key)}."
        )
    return key


def _load_max_bytes() -> int:
    """The size at which log() rotates; 0 means never."""
    raw = os.environ.get("AUDIT_MAX_BYTES", "").strip()
    if not raw:
        return _DEFAULT_MAX_BYTES
    if not raw.isdecimal():
        raise RuntimeError(
            f"AUDIT_MAX_BYTES must be a whole number of bytes (0 = never "
            f"rotate by size), got {raw!r}."
        )
    return int(raw)


_MAX_BYTES = _load_max_bytes()
_KEY = _load_key()
MODE = "encrypted" if _KEY else "plaintext"


def _get_key() -> bytes | None:
    return _KEY


def _hash_line(line: str) -> str:
    """Chain link for `line`: HMAC-SHA256 under AUDIT_KEY if set, else a plain
    SHA-256 (unkeyed — plaintext mode has no secret to key it with, so the
    chain there only catches accidental corruption, not deliberate tampering;
    that's what plaintext mode already gives up)."""
    if _KEY:
        return hmac.new(_KEY, line.encode(), hashlib.sha256).hexdigest()
    return hashlib.sha256(line.encode()).hexdigest()


def _encode(payload: str, key: bytes | None) -> str:
    if key:
        nonce = os.urandom(12)
        ct = AESGCM(key).encrypt(nonce, payload.encode(), None)
        return base64.urlsafe_b64encode(nonce + ct).decode().rstrip("=")
    return payload


def _decode(line: str, key: bytes | None) -> str:
    if key:
        padded = line + "=" * (-len(line) % 4)
        raw = base64.urlsafe_b64decode(padded)
        nonce, ct = raw[:12], raw[12:]
        return AESGCM(key).decrypt(nonce, ct, None).decode()
    return line


def _tail_lines(path: Path, limit: int) -> list[str]:
    """The last `limit` non-blank lines, oldest first, read backwards from
    the end so the cost depends on those lines and not on the file's size."""
    if limit <= 0:
        return []
    with open(path, "rb") as f:
        pos = f.seek(0, os.SEEK_END)
        blocks: list[bytes] = []
        newlines = 0
        complete = 0  # non-blank lines known to be whole in `blocks`
        while pos > 0 and complete < limit:
            size = min(_TAIL_BLOCK, pos)
            pos -= size
            f.seek(pos)
            blocks.append(f.read(size))
            newlines += blocks[-1].count(b"\n")
            # Join only once there could be enough lines: joining per block
            # would make a long tail quadratic.
            if newlines > limit:
                blocks = [b"".join(reversed(blocks))]
                # The first piece may be cut off, unless it starts the file.
                pieces = blocks[0].split(b"\n")[1:]
                complete = sum(1 for p in pieces if p.strip())
    lines = b"".join(reversed(blocks)).split(b"\n")
    if pos > 0:
        lines = lines[1:]
    found = [l.decode("utf-8", "replace").strip() for l in lines if l.strip()]
    return found[-limit:]


def _load_state() -> None:
    """Recover _seq and _prev_hash from the last line of an existing log."""
    global _seq, _prev_hash
    if not LOG_PATH.exists():
        return
    key = _get_key()
    lines = _tail_lines(LOG_PATH, 1)
    if not lines:
        return
    last_line = lines[-1]
    _prev_hash = _hash_line(last_line)
    try:
        payload = json.loads(_decode(last_line, key))
        _seq = payload.get("seq", 0)
    except Exception:
        pass  # corrupted last line — seq stays at 0, chain breaks on next write


def _write(event: str, **kwargs) -> None:
    """Append one record. The caller holds _lock."""
    global _seq, _prev_hash
    _seq += 1
    record = {
        "seq": _seq,
        "prev": _prev_hash,
        "ts": datetime.now(timezone.utc).isoformat(),
        "event": event,
        **kwargs,
    }
    line = _encode(json.dumps(record, separators=(",", ":")), _get_key())
    _prev_hash = _hash_line(line)
    with open(LOG_PATH, "a", encoding="utf-8") as f:
        f.write(line + "\n")


def _size() -> int:
    try:
        return LOG_PATH.stat().st_size
    except FileNotFoundError:
        return 0


def log(event: str, **kwargs) -> None:
    with _lock:
        if _MAX_BYTES and _size() >= _MAX_BYTES:
            try:
                _rotate("size")
            except OSError as exc:
                # An oversized log is better than a missing record.
                warnings.warn(f"Audit log rotation failed: {exc}", stacklevel=2)
        _write(event, **kwargs)


def _decode_entry(line: str) -> dict:
    try:
        return json.loads(_decode(line, _get_key()))
    except Exception:
        return {"error": "decryption_failed", "preview": line[:40]}


def read_log(limit: int = 500) -> list[dict]:
    """Decrypt and return the last `limit` records for UI display.

    Continues into the archive after a size rotation, which nobody asked for
    and shouldn't empty the page. After an operator's clear it stops at the
    live file.
    """
    entries: list[dict] = []
    path = LOG_PATH
    with _lock:
        while len(entries) < limit and path.exists():
            wanted = limit - len(entries)
            older = [_decode_entry(l) for l in _tail_lines(path, wanted)]
            entries = older + entries
            if not older or len(older) == wanted:
                break
            first = older[0]
            if first.get("event") != "log_rotated" or first.get("trigger") != "size":
                break
            # Only the name: archives sit beside the log, wherever that is now.
            archived = Path(str(first.get("archived", ""))).name
            if not archived or archived == path.name:
                break
            path = LOG_PATH.with_name(archived)
    return entries


def _archive_path() -> Path:
    """An unused archive name. rename() replaces an existing file, so two
    rotations in one second must not get the same one."""
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    path = LOG_PATH.with_name(f"audit.{ts}.jsonl")
    n = 1
    while path.exists():
        path = LOG_PATH.with_name(f"audit.{ts}-{n}.jsonl")
        n += 1
    return path


def _rotate(trigger: str) -> str:
    """rotate_log()'s body. The caller holds _lock."""
    global _seq, _prev_hash
    archive_path = ""
    chain_from = ""
    if _size() > 0:
        archive = _archive_path()
        LOG_PATH.rename(archive)
        archive_path = str(archive)
        chain_from = _prev_hash
    _seq = 0
    _prev_hash = chain_from
    _write("log_rotated", archived=archive_path, trigger=trigger)
    return archive_path


def rotate_log(trigger: str = "operator") -> str:
    """
    Archive the current log and start a new one. The chain spans the
    rotation: the new log's first record carries the archive's final line
    hash as its `prev`, rather than resetting to "" — an empty `prev` on a
    non-first file would otherwise look identical to (and be indistinguishable
    from) a legitimately fresh log, letting a rotation quietly sever history
    without verify() ever flagging it.

    That first record also names what set it off: "operator" (the clear
    button) or "size" (log() reaching AUDIT_MAX_BYTES).
    Returns the archive path. Replaces clear_log().
    """
    with _lock:
        return _rotate(trigger)


# Recover continuity on import, then record the active mode as the first
# thing anyone reading this process's slice of the log will see.
_load_state()
log("audit_log_opened", mode=MODE)
