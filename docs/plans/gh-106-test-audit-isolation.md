# Plan: Keep the test suite out of the real audit logs

Issue: #106 · Status: done · Accepted: 2026-12-20

## Intent
A `pytest tests/` run appends records to two real audit logs: one `audit_log_opened` record to `chat-ui/audit.jsonl` and one to `enterprise/orchestrator/audit.jsonl`. After the fix, a full `scripts/verify.sh --all` writes nothing to either. The tests that exercise the audit log keep their own temporary paths.

## What writes, measured 2026-12-20
I snapshotted every file in the repo (size and mtime) before and after `import backend` and before and after `pytest tests/`. Then I compared those changes against an idle window with the live stack running.

- **`chat-ui/audit.jsonl`**: one record per run. `audit.py` ends with `log("audit_log_opened", mode=MODE)` at import. The first test module that imports `audit`, directly or through `backend`, does so with `AUDIT_LOG_PATH` unset, so the record goes to the real log. If `enterprise_loop` happens to be imported first, its override sends the record to the enterprise log instead. Either way it is a real log.
- **`enterprise/orchestrator/audit.jsonl`**: one record per run, 265 bytes, encrypted with the `.env` `AUDIT_KEY`. This log doesn't change while idle, so the record comes from the tests. `test_m10_orchestrator_audit.py::test_orchestrator_never_writes_to_a_plants_audit_log` removes `ENTERPRISE_AUDIT_LOG_PATH` on purpose so it can check the default path. Its subprocess then imports the real `audit`, which writes `audit_log_opened` to the real enterprise log.
- **Nothing else.** `metrics.db`, `vapid_private.pem`, `data/` and the LadybugDB/DuckDB files are unchanged. The tests that touch them already redirect them (`_METRICS_DB`, `METRICS_DB_PATH`, `VAPID_KEY_PATH`, conftest's `tmp_path` graph). The chat-ui logs grow at the same rate while idle: the running stack writes them, and their latest lines during the run were a live diagnosis.
- **Side effect:** `enterprise_loop` sets `os.environ["AUDIT_LOG_PATH"]` at import, and the change lasts for the rest of the session. Every later subprocess inherits the enterprise path.

## Files that change
- `tests/test_audit_isolation.py` (new): the proof tests below.
- `tests/conftest.py`: before any test module is imported, point `AUDIT_LOG_PATH` and `ENTERPRISE_AUDIT_LOG_PATH` at files in a per-session scratch directory (`tempfile.mkdtemp`, removed at exit). This overrides any value from the developer's shell. `load_dotenv()` doesn't override an existing variable, so `.env` can't send them back to a real log.
- `tests/test_m10_orchestrator_audit.py`: the default-path test keeps its check but stops writing. Its subprocess puts a stub `audit` module in `sys.modules` first. The stub records `os.environ["AUDIT_LOG_PATH"]` at the moment `enterprise_loop` imports it, and the test asserts that value is the default path. That's the contract under test: the override is in place before `audit` is imported. `test_audit.py` already covers `audit` reading the variable at import.

## Order of work
1. Write `tests/test_audit_isolation.py`:
   - `test_suite_audit_log_is_outside_the_repo`: `audit.LOG_PATH` doesn't resolve to a path under the repo root.
   - `test_subprocesses_get_scratch_audit_paths`: both environment variables are set, and both point outside the repo.

   Run them and confirm both fail for the reason above: the path is the real log, and the variables are unset. Commit them alone as `Add failing test for #106`.
2. Tests lock: see Risks. The fix is in test infrastructure.
3. Add the session setup to `conftest.py` and rewrite the subprocess test. Run `scripts/verify.sh --all`.
4. Run the snapshot check from Proof, then review against REVIEW.md.

## Risks
- **The tests lock blocks the fix itself.** The guard-paths hook blocks every edit under `tests/`, and both fixes live there. I propose skipping the lock for this issue. The guard instead: the fix commit must leave `tests/test_audit_isolation.py` unchanged, and the diff will show that. The alternative would be a root `conftest.py` outside `tests/`, which only gets around the hook without changing anything.
- **The stub could hide a regression.** If `enterprise_loop` stopped setting the variable before `import audit`, the stub would capture the plant path and the test would still fail, so it still guards the real contract. It doesn't check `audit.LOG_PATH`, but `test_audit.py` covers that.
- **Tests that rely on the default path.** `test_audit.py` and `test_approval_flow.py` set their own `AUDIT_LOG_PATH` with monkeypatch, which still overrides the session value. Any other test that relies on the real default would show up as a failure in `verify.sh`.
- **A size check would be flaky.** The live stack keeps writing `chat-ui/audit.jsonl`, which is already 239 MB, so the tests check paths instead.

## Rejected alternatives
- **Making `audit_log_opened` lazy** (write it on the first real `log()` call): this changes what the production log records to suit the tests.
- **Setting the variables in `scripts/verify.sh`**: a bare `pytest tests/` would still write.
- **The issue's example test** (record the real log's size, import `backend` in a subprocess, compare): the live stack writes the same file, so this fails whenever the stack is running.
- **`pytest-env` in pyproject**: adds a dependency to do what four lines of conftest do.

## Proof
- `tests/test_audit_isolation.py` fails before the fix and passes after.
- `tests/test_m10_orchestrator_audit.py::test_orchestrator_never_writes_to_a_plants_audit_log` passes and no longer writes.
- The snapshot check: with the stack running, run `scripts/verify.sh --all`. `enterprise/orchestrator/audit.jsonl` is byte-for-byte unchanged. Every record appended to `chat-ui/audit.jsonl` during the run, decrypted with `AUDIT_KEY`, comes from the live stack: none is an `audit_log_opened` from the test process.
- `scripts/verify.sh --all` ends with `VERIFY OK`.

## Changes during build
- `test_suite_audit_log_is_outside_the_repo` fails when run alone, but it passes in the full suite before the fix. By the time it runs, `test_audit.py` has reloaded `audit` with a temporary path, after the real-log write already happened. `test_subprocesses_get_scratch_audit_paths` fails either way, so together they cover the bug. Neither changed after the failing-test commit.
- The stub `audit` comes from a meta-path finder, not a `sys.modules` entry or a path entry. A `sys.modules` entry would be created too early to see the environment at import time, and `enterprise_loop` puts chat-ui first on `sys.path`, which would beat a stub file.
- The snapshot check, with the stack running: after `scripts/verify.sh --all` (479 pytest, 242 vitest, `VERIFY OK`), `enterprise/orchestrator/audit.jsonl` stayed at 13,684 bytes, and `chat-ui/audit.jsonl` gained no records.
- Tests weren't locked, as agreed.
