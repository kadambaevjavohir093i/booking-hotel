# AGENTS.md — the central brain

Every AI that works on this repo reads this file first: Claude, Codex/ChatGPT,
Gemini, Copilot, Cursor, Windsurf, Aider, whatever comes next. Tool-specific
files (`CLAUDE.md`, `GEMINI.md`, `.github/copilot-instructions.md`,
`.aider.conf.yml`) only point here. **Change the rules here, never there.**

Several AIs take turns on this project and none of them remembers the others.
The only shared memory is this file, the `brain/` folder and git. Treat them
as the handover between shifts.

## 1. The protocol: read → claim → work → write back

**Start of every session — before touching code:**

1. `git pull` (another AI may have pushed since you last looked).
2. Read `brain/STATUS.md` — where the project stands, what is claimed, what's next.
3. Read the newest 3 entries in `brain/LOG.md` — what the previous AIs did and left half-done.
4. Read `brain/DECISIONS.md` — settled choices. **Do not reverse one unless the human asks you to.**

**Before you start a task:** put it under *In progress* in `brain/STATUS.md`
with your name (`Claude Code`, `Codex`, `Gemini CLI`, `Cursor`, `Copilot`, …)
and the branch. If another AI already holds it, pick something else or ask
the human.

**Before you end the session — even if the task isn't finished:**

1. Add an entry at the **top** of `brain/LOG.md` using the template there.
2. Update `brain/STATUS.md`: move your task out of *In progress*, and make
   *Next up* say what to do next plainly enough to start cold.
3. If you made a choice a later AI might reasonably undo, add it to
   `brain/DECISIONS.md` with the reason.
4. Run `pytest` and put the result in your log entry.
5. Commit the brain updates **in the same commit** as the code they describe.

Write for a reader who has none of your conversation. "Fixed the bug we
discussed" is useless; "`parse_request` dropped the check-in date when the
month was in Uzbek; fixed in `bot/parsing.py`, test added" is what we need.

If `brain/LOG.md` conflicts on merge, keep both entries, newest first.

## 2. The project in 30 seconds

A Telegram bot. The user sends "address, N nights, N beds" in English, Russian
or Uzbek. **Search mode** (no credentials) replies with Booking.com links
pre-filled with dates and guests. **Booking mode** (RateHawk B2B credentials)
finds a live rate, books it and pays from the agency deposit after a
confirmation tap. Python 3.11+, `python-telegram-bot` 21, `httpx`, SQLite.

The full user-facing docs are in `README.md`.

## 3. Commands

```bash
pip install -r requirements-dev.txt   # deps + pytest
pytest                                 # whole suite, offline, under 2 s
python -m bot                          # run the bot (needs TELEGRAM_BOT_TOKEN in .env)
docker compose up -d --build           # run in Docker
python brain/brain.py status           # where the project stands
python brain/brain.py pack             # bundle the brain for a chat AI (see brain/README.md)
```

## 4. Map

```
bot/__main__.py        entry point: wiring, picks search vs booking mode
bot/config.py          environment → frozen Settings dataclass
bot/parsing.py         free-form message → BookingRequest (en/ru/uz)
bot/geocode.py         Nominatim (address → coords) + Overpass (hotels nearby)
bot/handlers.py        Telegram commands, /book conversation, inline keyboards
bot/booking_flow.py    Telegram side of booking: quotes, confirm gate, spend limit
bot/booking.py         THE paying flow: prebook → form → finish → poll. All money moves here.
bot/storage.py         SQLite: search log, guest profiles, orders
bot/formatting.py      Telegram HTML rendering
bot/providers/base.py  SearchQuery / Hotel / SearchResult + HotelProvider protocol
bot/providers/deeplink.py   default provider, no keys
bot/providers/demand_api.py Booking.com Demand API (search only, partners only)
bot/providers/ratehawk.py   RateHawk / ETG API v3: search, book, pay, cancel
tests/                 pytest, everything against httpx.MockTransport
brain/                 shared memory for AIs: STATUS, DECISIONS, LOG
```

## 5. Hard rules — this bot spends real money

- **Never weaken a safety default** without the human explicitly asking:
  `RATEHAWK_DRY_RUN=true`, `AUTO_CONFIRM=false`, `MAX_BOOKING_AMOUNT=500`,
  `RATEHAWK_PRICE_TOLERANCE=0.02`, `RATEHAWK_PREFER_REFUNDABLE=true`.
- **No card data, ever.** No card number, CVC, expiry or PAN field in any
  request, model or log. Rates that need a card are refused. A test enforces
  this; don't delete or loosen it.
- **Money moves only in `bot/booking.py`.** Don't add a second path that calls
  `order/booking/finish`.
- **`partner_order_id` is generated once per attempt and reused on retry.**
  That's what stops double-booking. Keep it that way.
- **Tests never touch the network.** Use `httpx.MockTransport`, like the existing tests.
- **Secrets stay out of git and out of `brain/`.** `.env` is gitignored. Never
  write a token or key into any file you commit, including log entries.

## 6. Code conventions

- `from __future__ import annotations` at the top of every module, plus a
  one-line module docstring saying what the module is for.
- Type hints everywhere, `X | None` style. Dataclasses for data, `frozen=True`
  for value objects (`Settings`, `SearchQuery`).
- `log = logging.getLogger(__name__)` per module; no `print` in `bot/`.
- All HTTP is async `httpx`. New providers implement `HotelProvider` from
  `bot/providers/base.py`.
- Every new setting is an environment variable: add it to `Settings`,
  `.env.example` and the table in `README.md`.
- New behaviour gets a test. A bug fix gets a test that fails without it.
- Comments explain *why*, not *what*.

## 7. Git

- Work on the branch the human names. If none, create `<tool>/<topic>`
  (e.g. `codex/uzbek-dates`). One AI per branch at a time.
- Commit messages: a short imperative summary line, then a body saying what
  changed and why (see `git log` for the house style).
- Push when you finish so the next AI, which may run somewhere else, sees your work.
