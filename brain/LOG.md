# Log

One entry per AI session, **newest at the top**. Read the top three before you
start; add yours before you finish. Write for someone with none of your
conversation.

Template (or run `python brain/brain.py log --help`):

```
## YYYY-MM-DD · <AI / tool> · branch `<branch>`

- **Did:** what changed and why, in a sentence or three.
- **Files:** the main ones touched.
- **Tests:** `pytest` → N passed (or why it wasn't run).
- **Next:** the very next step, concrete enough to start cold.
- **Heads-up:** traps, half-done work, anything surprising. (optional)
```

<!-- new entries go below this line -->

## 2026-12-08 · Claude Code · branch `claude/vigilant-wozniak-3s9trh`

- **Did:** Set up the central brain so several AIs can work on this project in
  turn. `AGENTS.md` is the one instruction file; `CLAUDE.md`, `GEMINI.md`,
  `.github/copilot-instructions.md` and `.aider.conf.yml` point to it. Shared
  memory lives in `brain/` (STATUS, DECISIONS, LOG). `brain/brain.py` has
  `status`, `log` and `pack` (bundles the brain for chat AIs that can't see
  the repo). No bot code changed.
- **Files:** `AGENTS.md`, `CLAUDE.md`, `GEMINI.md`,
  `.github/copilot-instructions.md`, `.aider.conf.yml`, `brain/*`,
  `tests/test_brain.py`, `README.md`, `.gitignore`.
- **Tests:** `pytest` → 96 passed (79 bot + 17 brain).
- **Next:** RateHawk sandbox verification, once the human has sandbox keys
  (see STATUS, Next up #1).
- **Heads-up:** The two entries below were rebuilt from git history; they
  predate the brain.

## 2026-08-21 · Claude · (from git history, commit `f829ed7`)

- **Did:** Added the RateHawk backend: search live rates, prebook, book, pay
  from deposit, poll status, cancel. Confirm gate with quote expiry, spend
  limit and ownership checks. `/setup`, `/orders`, `/cancel_order`, `/forget`.
  "N days" now counts from today.
- **Files:** `bot/providers/ratehawk.py`, `bot/booking.py`,
  `bot/booking_flow.py`, `bot/handlers.py`, `bot/storage.py`.
- **Tests:** 79 passed, all against a mocked transport.
- **Next:** Verify endpoints and payloads against the RateHawk sandbox.

## 2026-08-18 · Claude · (from git history, commit `654d6a4`)

- **Did:** First version of the bot: free-text parsing (en/ru/uz), Nominatim
  + Overpass geocoding, Booking.com deep links, optional Demand API search,
  `/book` conversation, `/history`, SQLite log.
- **Tests:** 39 passed.
