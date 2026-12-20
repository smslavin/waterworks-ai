"""The suite never writes to a real audit log (gh-106). audit.py records
audit_log_opened as soon as it is imported, so the path has to be redirected
before any test module imports it, and subprocesses inherit that redirect.
Checked by path, not by the real log's size: the running stack writes to
chat-ui/audit.jsonl too."""

import os
from pathlib import Path

root = Path(__file__).parent.parent.resolve()


def _inside_repo(path) -> bool:
    return root in Path(path).resolve().parents


def test_suite_audit_log_is_outside_the_repo():
    import audit

    assert not _inside_repo(audit.LOG_PATH), audit.LOG_PATH


def test_subprocesses_get_scratch_audit_paths():
    for var in ("AUDIT_LOG_PATH", "ENTERPRISE_AUDIT_LOG_PATH"):
        value = os.environ.get(var)
        assert value, f"{var} is unset, so a subprocess would use the real log"
        assert not _inside_repo(value), f"{var}={value}"
