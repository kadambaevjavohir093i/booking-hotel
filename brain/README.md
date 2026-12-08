# The central brain

One project, many AIs. Every AI that works here reads the same rules and the
same memory, and leaves notes for the next one, so you can switch from Claude to
ChatGPT to Gemini to Cursor without re-explaining anything.

```
AGENTS.md            the rules: protocol, project map, hard safety rules, conventions
brain/STATUS.md      where things stand: in progress, next up, blocked
brain/DECISIONS.md   settled choices and why, so no AI undoes them
brain/LOG.md         one entry per session, newest first: did / next / heads-up
brain/brain.py       status · log · pack
```

Everything is plain markdown in git, so any AI can read it and git carries it
between your laptop and cloud sessions.

## Which AI reads what

| AI | Picks up the brain by itself through |
|----|--------------------------------------|
| Claude Code | `CLAUDE.md` → imports `AGENTS.md` |
| Codex (CLI, IDE, cloud) | `AGENTS.md` |
| Cursor, Windsurf | `AGENTS.md` |
| GitHub Copilot | `.github/copilot-instructions.md`, and `AGENTS.md` in recent VS Code and the coding agent |
| Gemini CLI | `GEMINI.md` → imports `AGENTS.md` |
| Aider | `.aider.conf.yml` loads `AGENTS.md` and the brain files |
| Jules, Amp, Zed and most newer agents | `AGENTS.md` |
| ChatGPT, Gemini, Claude, DeepSeek… **in the browser** | nothing: they can't see the repo, so use `pack` (below) |

If an AI ever seems to ignore it, start with: **"Read AGENTS.md and follow its protocol."**

## Using it

### Coding AIs (they can see the repo)

Just give the task. They read the brain at the start and update it at the end;
that's in `AGENTS.md`. Before you switch to a different AI, make sure the last
one committed and pushed, so the next one gets its notes.

### Chat AIs in the browser

```bash
python brain/brain.py pack                                  # the brain only
python brain/brain.py pack --files bot/parsing.py tests/    # plus the code you're working on
python brain/brain.py pack --all                            # the whole project (~40k tokens)
```

Upload or paste `brain/pack.md` into the chat; it tells the AI how to behave.
Work as usual. When you're done, say **wrap up**: it replies with a log entry
and the STATUS changes. Paste the entry at the top of `brain/LOG.md` (just
under the marker line) or record it with:

```bash
python brain/brain.py log --ai ChatGPT --did "Fixed Uzbek month names in parsing" --files bot/parsing.py --tests "pytest -> 97 passed" --next "Verify RateHawk sandbox"
```

Then commit. `brain/pack.md` is gitignored: it's a throwaway copy. Never
include `.env`; `pack` refuses it anyway.

### Where am I?

```bash
python brain/brain.py status
```

prints the branch, `STATUS.md`, and the newest log entry.

## Your part

- **Set priorities** in *Next up* in `brain/STATUS.md`. AIs work from the top.
- **Own the decisions.** AIs may propose changes to `DECISIONS.md`; a decision
  only gets reversed when you say so.
- **Two AIs at once?** Give each its own branch. They claim tasks in
  *In progress* so they don't collide.
- **Change the rules** in `AGENTS.md` only. The tool files just point to it,
  and `tests/test_brain.py` fails if one stops pointing there or grows its
  own copy of the rules.
