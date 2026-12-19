# Agent Instructions

Read [CLAUDE.md](CLAUDE.md) first. Its "How work flows here" section applies to every
agent working in this repo:

- **Work items are GitHub issues** (`gh issue list`, `gh issue view <n>`). Assign
  yourself to mark one in progress; a merged PR with `Closes #<n>` marks it done.
- **Plan before code** in `docs/plans/gh-<n>-<slug>.md` (template: `docs/plans/_template.md`).
- **Verify** with `scripts/verify.sh`; it must end with `VERIFY OK`.
- **Review** against [REVIEW.md](REVIEW.md).
- **Parallel work**: one issue per git worktree, only when the plans touch different files.

Do not commit or push unless the user asks.

## Non-Interactive Shell Commands

**ALWAYS use non-interactive flags** with file operations to avoid hanging on confirmation prompts.

Shell commands like `cp`, `mv`, and `rm` may be aliased to include `-i` (interactive) mode on some systems, causing the agent to hang indefinitely waiting for y/n input.

**Use these forms instead:**
```bash
# Force overwrite without prompting
cp -f source dest           # NOT: cp source dest
mv -f source dest           # NOT: mv source dest
rm -f file                  # NOT: rm file

# For recursive operations
rm -rf directory            # NOT: rm -r directory
cp -rf source dest          # NOT: cp -r source dest
```

**Other commands that may prompt:**
- `scp` - use `-o BatchMode=yes` for non-interactive
- `ssh` - use `-o BatchMode=yes` to fail instead of prompting
- `apt-get` - use `-y` flag
- `brew` - use `HOMEBREW_NO_AUTO_UPDATE=1` env var
