"""Build the /api/chat streams that scripts/ui-check.mjs replays.

Each fixtures/<name>.md is a model response as the model wrote it. It is
streamed in small chunks through chat-ui's real verdict.annotate(), so the
.sse output carries the same verdict events the backend would send,
including the mid-stream early verdict (fieldworks-core#52).

    .venv/bin/python scripts/ui-fixtures/make_fixtures.py
"""

import asyncio
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "chat-ui"))

import verdict  # noqa: E402

CHUNK = 24  # characters per text event, roughly a model token burst


async def _stream(text: str):
    for i in range(0, len(text), CHUNK):
        yield json.dumps({"type": "text", "text": text[i : i + CHUNK]})
    yield json.dumps({"type": "done", "input_tokens": 1200})


async def _build(text: str) -> str:
    events = [e async for e in verdict.annotate(_stream(text))]
    return "".join(f"data: {e}\n\n" for e in events)


def main() -> None:
    for src in sorted((HERE / "fixtures").glob("*.md")):
        out = src.with_suffix(".sse")
        out.write_text(asyncio.run(_build(src.read_text())))
        print(f"{src.name} -> {out.name}")


if __name__ == "__main__":
    main()
