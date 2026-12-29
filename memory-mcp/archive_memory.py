"""Move automatic entries out of the specialists' memory files (gh-143).

Until v3.11.0, chat-ui added an entry after every confident finding. This moves
those to an archive and keeps what operators saved.

  uv run python archive_memory.py            # show what it would do
  uv run python archive_memory.py --apply    # do it

Stop memory-mcp first. --apply copies the files to before-archive-<time>/, adds
the automatic entries to archive/<specialist>.md, then takes them out of the
file. Both folders are in the memory folder. Nothing is deleted, and a second
run moves nothing.
"""

import argparse
import os
import re
import shutil
import socket
import sys
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv

# Bytes, not text: what isn't moved must stay exactly as it was.
_ENTRY_START = re.compile(rb"^(?=## \d{4}-\d\d-\d\d \d\d:\d\d UTC\r?$)", re.M)
_AUTOMATIC = re.compile(rb"## [^\n]*\nSession [0-9a-f]{8}: ")


def split(content: bytes) -> tuple[list[bytes], list[bytes]]:
    """(automatic entries, everything else), each in file order."""
    parts = [p for p in _ENTRY_START.split(content) if p]
    automatic = [p for p in parts if _AUTOMATIC.match(p)]
    return automatic, [p for p in parts if not _AUTOMATIC.match(p)]


def _archive(path: Path, automatic: list[bytes], rest: list[bytes]) -> None:
    # The archive first: if this stops halfway, an entry is in both, never lost.
    archive = path.parent / "archive"
    archive.mkdir(exist_ok=True)
    with open(archive / path.name, "ab") as f:
        f.write(b"".join(automatic))
        f.flush()
        os.fsync(f.fileno())
    new = path.with_suffix(".tmp")
    new.write_bytes(b"".join(rest))
    shutil.copymode(path, new)
    os.replace(new, path)


def _memory_mcp_runs() -> bool:
    port = int(os.environ.get("MEMORY_MCP_PORT", 8006))
    with socket.socket() as s:
        s.settimeout(1)
        return s.connect_ex(("127.0.0.1", port)) == 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--dir", help="memory folder (default: SPECIALIST_MEMORY_DIR)")
    parser.add_argument("--apply", action="store_true", help="move the entries")
    args = parser.parse_args(argv)

    here = Path(__file__).parent
    default = os.environ.get("SPECIALIST_MEMORY_DIR", "../data/specialist-memory")
    folder = Path(args.dir) if args.dir else (here / default).resolve()
    if not folder.is_dir():
        print(f"No memory folder at {folder}", file=sys.stderr)
        return 1
    if _memory_mcp_runs():
        print("memory-mcp is running. Stop it first.", file=sys.stderr)
        return 1

    print(folder)
    found = {}
    for path in sorted(folder.glob("*.md")):
        automatic, rest = split(path.read_bytes())
        kept = sum(1 for p in rest if p.strip())
        print(f"  {path.name}: {len(automatic)} to archive, {kept} to keep")
        if automatic:
            found[path] = (automatic, rest)

    if not args.apply:
        print("Nothing written. Run again with --apply.")
    elif found:
        backup = folder / f"before-archive-{datetime.now():%Y%m%d-%H%M%S}"
        backup.mkdir()
        for path in found:
            shutil.copy2(path, backup)
        print(f"Copied the files to {backup}")
        for path, (automatic, rest) in found.items():
            _archive(path, automatic, rest)
        print(f"Archived {sum(len(a) for a, _ in found.values())}.")
    return 0


if __name__ == "__main__":
    load_dotenv(Path(__file__).parent.parent / ".env")
    sys.exit(main())
