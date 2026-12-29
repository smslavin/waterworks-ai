"""The trust mode this plant runs in (spec Part III, Trust Mode; gh-148).

topology.yaml's facility.trust_mode names it, and fieldworks.trust says what
happens to a proposed action in each mode. SUPERVISED and ADVISORY are honored.
COLLABORATIVE and AUTONOMOUS would write without a person, and what they need
for that (range and limit checks before the write, telling the operator) isn't
built. They run as SUPERVISED, which asks for more approval and never less, and
the pages say so.
"""

from fieldworks.trust import TrustMode
from topology import load as _load_topology

_HONORED = (TrustMode.SUPERVISED, TrustMode.ADVISORY)


def in_force(configured: str) -> TrustMode:
    mode = TrustMode.parse(configured)
    return mode if mode in _HONORED else TrustMode.SUPERVISED


CONFIGURED = _load_topology().facility.trust_mode
MODE = in_force(CONFIGURED)


def advisory() -> bool:
    """Whether agents may only recommend. Then no control write may run."""
    return MODE == TrustMode.ADVISORY
