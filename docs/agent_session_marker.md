# The agent-session marker

`PYAUTO_WT_FORCE=1` makes `worktree_remove` discard a worktree that is dirty or
whose task is unmerged. It is the human's tool for abandoned work, and an agent
never sets it (`skills/prm/reference.md`). `bin/worktree.sh` refuses it in any
session that carries one of these markers:

| Marker | Who sets it |
|---|---|
| `PYAUTO_SHIFT_WORKER=1` | The shift watcher, for its workers and close-outs. |
| `CLAUDECODE` (any value) | Claude Code, in a chat session and in every sub-agent and tool call it launches. |
| `PYAUTO_AGENT_SESSION` (any value) | You, once, for Codex and any other agent harness (below). |

A plain terminal carries none of them, so the override still works there.

## Install `PYAUTO_AGENT_SESSION`

Agents never edit your dotfiles, so you install this yourself.

**Codex.** Add to `~/.codex/config.toml`:

```toml
[shell_environment_policy]
set = { PYAUTO_AGENT_SESSION = "1" }
```

If the file already has a `[shell_environment_policy]` table, add the `set`
line to it.

**Claude Code (optional).** Claude Code already sets `CLAUDECODE`. To carry the
second marker too, add to the `env` block of `~/.claude/settings.json`:

```json
"env": {
  "PYAUTO_AGENT_SESSION": "1"
}
```

Check it from a new agent session: `worktree_remove` with `PYAUTO_WT_FORCE=1`
should refuse and name the marker.

## Running the override yourself

Run it from a plain terminal, not as a `!` command inside a Claude chat. A `!`
command runs in the chat's shell, which carries `CLAUDECODE`, so it is refused
too.
