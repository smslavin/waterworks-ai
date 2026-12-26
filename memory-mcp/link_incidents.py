"""Link old incidents to the units their diagnosis names (gh-137).

Until fieldworks-core 1.12.0 every incident was saved without a link, so no
unit had a history. One diagnosis was saved once per unit in the specialist's
area; this links one copy to each of those units that the text names.

  uv run python link_incidents.py            # show what it would do
  uv run python link_incidents.py --apply    # do it

Stop memory-mcp first. --apply copies the database, then adds every link in
one statement. No incident is edited or deleted, and a second run adds
nothing.
"""

import argparse
import os
import re
import shutil
import socket
import sys
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

import ladybug as lb
from dotenv import load_dotenv

# An old parser kept whatever followed the verdict: "**anomaly_detected**_(...)".
_VERDICT = re.compile(r"\W*(fault|anomaly)_detected")


def _rows(conn, cypher: str, parameters: dict | None = None) -> list[dict]:
    return list(conn.execute(cypher, parameters or {}).rows_as_dict())


def _named(text: str, units: list[dict]) -> list[dict]:
    # New incidents go to the units the finding lists. Old ones have no list.
    return [
        u
        for u in units
        if re.search(rf"(?<!\w){re.escape(u['name'])}(?!\w)", text, re.I)
    ]


def _units_by_area_size(conn) -> dict[int, list[dict]]:
    """How many copies a diagnosis has says which area it is from. Areas of
    the same size can't be told apart, so they are left out."""
    areas = defaultdict(list)
    for row in _rows(
        conn,
        "MATCH (a:ProcessArea)-[:CONTAINS_EQUIPMENT]->(e:Equipment) "
        "RETURN a.id AS area, e.id AS id, e.name AS name ORDER BY id",
    ):
        areas[row["area"]].append(row)
    sizes = Counter(len(units) for units in areas.values())
    return {len(u): u for u in areas.values() if sizes[len(u)] == 1}


def plan(conn) -> tuple[list[dict], Counter, list[str]]:
    """The links to add, the incidents counted by outcome, and the diagnoses
    whose area is unclear."""
    diagnoses = defaultdict(list)
    for row in _rows(
        conn,
        "MATCH (i:Incident) OPTIONAL MATCH (i)-[r:INCIDENT_ON]->(:Equipment) "
        "RETURN i.id AS id, i.session_id AS session, i.diagnosis AS text, "
        "i.status AS status, i.confidence AS confidence, count(r) AS links "
        "ORDER BY id",
    ):
        key = (row["session"], row["text"], row["status"], row["confidence"])
        diagnoses[key].append(row)

    by_size = _units_by_area_size(conn)
    links, counts, unclear = [], Counter(), []
    for (session, text, status, _), copies in diagnoses.items():
        if any(c["links"] for c in copies):
            counts["in a diagnosis already linked"] += len(copies)
        elif not _VERDICT.match(status or ""):
            counts["left, no verdict"] += len(copies)
        elif len(copies) not in by_size:
            counts["left, area unclear"] += len(copies)
            unclear.append(f"session {session}: {len(copies)} copies")
        else:
            named = _named(text or "", by_size[len(copies)])
            links += [
                {"incident": c["id"], "unit": u["id"], "name": u["name"]}
                for c, u in zip(copies, named)
            ]
            counts["left, unit not named"] += len(copies) - len(named)
    return links, counts, unclear


def _copy_database(path: Path) -> Path:
    target = path.parent / f"before-link-{datetime.now():%Y%m%d-%H%M%S}"
    target.mkdir()
    for file in path.parent.glob(path.name + "*"):  # the .wal holds data too
        shutil.copy2(file, target)
    return target


def _memory_mcp_runs() -> bool:
    port = int(os.environ.get("MEMORY_MCP_PORT", 8006))
    with socket.socket() as s:
        s.settimeout(1)
        return s.connect_ex(("127.0.0.1", port)) == 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--db", help="graph file (default: LADYBUG_DB_PATH)")
    parser.add_argument("--apply", action="store_true", help="add the links")
    args = parser.parse_args(argv)

    here = Path(__file__).parent
    default = os.environ.get("LADYBUG_DB_PATH", "../data/ladybugdb/fieldworks.db")
    path = Path(args.db) if args.db else (here / default).resolve()
    if not path.exists():
        print(f"No graph at {path}", file=sys.stderr)
        return 1
    if _memory_mcp_runs():
        print("memory-mcp is running. Stop it first.", file=sys.stderr)
        return 1

    with lb.Database(str(path), read_only=True) as db, lb.Connection(db) as conn:
        links, counts, unclear = plan(conn)
    print(f"{path}\n  {len(links)} to link")
    for name, n in sorted(Counter(link["name"] for link in links).items()):
        print(f"    {name}: {n}")
    for outcome, n in sorted(counts.items()):
        print(f"  {n} {outcome}")
    for line in unclear:
        print(f"    {line}")

    if not args.apply:
        print("Nothing written. Run again with --apply.")
    elif links:
        print(f"Copied the database to {_copy_database(path)}")
        with lb.Database(str(path)) as db, lb.Connection(db) as conn:
            [row] = _rows(
                conn,
                "UNWIND $links AS l "
                "MATCH (i:Incident {id: l.incident}), (e:Equipment {id: l.unit}) "
                "CREATE (i)-[r:INCIDENT_ON]->(e) RETURN count(r) AS n",
                {"links": links},
            )
        print(f"Linked {row['n']}.")
    return 0


if __name__ == "__main__":
    load_dotenv(Path(__file__).parent.parent / ".env")
    sys.exit(main())
