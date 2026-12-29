"""How much of a specialist's memory file goes into its prompt (gh-143).

The file holds the insights operators saved for that specialist. memory-mcp
returns all of it; the prompt gets the newest entries that fit.
"""

import logging
import re

logger = logging.getLogger(__name__)

MAX_CHARS = 12_000  # about 3,000 tokens, in every session of that specialist

# Each entry starts with the line fieldworks-core's SpecialistMemory.append() writes.
_ENTRY_START = re.compile(r"^(?=## \d{4}-\d\d-\d\d \d\d:\d\d UTC$)", re.M)


def for_prompt(memory: str, specialist: str, limit: int = MAX_CHARS) -> str:
    """The newest whole entries of `memory`, up to `limit` characters, oldest
    first as in the file. The newest is always there, cut if it is too long."""
    entries = [e.strip() for e in _ENTRY_START.split(memory) if e.strip()]
    if not entries:
        return ""
    kept = [entries[-1][:limit]]
    size = len(kept[0])
    for entry in reversed(entries[:-1]):
        size += len(entry) + 2  # the blank line between entries
        if size > limit:
            break
        kept.insert(0, entry)

    if len(entries[-1]) > limit:
        logger.warning("The newest %s memory entry was cut to fit", specialist)
        kept[-1] += "\n[truncated]"
    if left_out := len(entries) - len(kept):
        logger.warning(
            "%s memory: %d older entries left out of the prompt, %d kept",
            specialist,
            left_out,
            len(kept),
        )
        kept.insert(0, f"[{left_out} older entries not shown]")
    return "\n\n".join(kept)
