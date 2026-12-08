# Status

_Last updated: 2026-12-08 by Claude Code_

The current state of the project, kept short. Every AI updates this before it
ends a session. History goes in `LOG.md`, not here.

## Where things stand

- **Search mode works.** Free-text parsing (en/ru/uz), geocoding via
  Nominatim + Overpass, Booking.com deep links with dates and guests filled in.
- **Booking mode is built but has never run against a real RateHawk
  account.** Search, prebook, form, finish, status polling and cancel are
  implemented from ETG's public API v3 docs and tested against a mocked API
  only. Endpoint paths and payloads still need checking against the sandbox.
- **Tests:** 96, all offline, all passing (79 for the bot, 17 for the brain).
- **Central brain** (`AGENTS.md` + `brain/`) set up so several AIs can share
  this project.

## In progress

Claim a task here before you start it, and remove it when you stop.

| Task | Who | Branch | Since |
|------|-----|--------|-------|
| — | — | — | — |

## Next up

In priority order. The human sets the order; AIs may add items at the bottom.

1. **Verify RateHawk against the sandbox.** Needs sandbox keys from the human
   (`RATEHAWK_API_URL=https://api-sandbox.ratehawk.com/api/b2b/v3`). Walk the
   flow with `RATEHAWK_DRY_RUN=true`, then fix any endpoint or payload that
   differs from `bot/providers/ratehawk.py`, with tests.

## Blocked / waiting on the human

- RateHawk B2B contract and sandbox credentials (blocks item 1 above).

## Later / ideas

- Nominatim and Overpass are free but rate-limited. If usage grows, self-host
  or switch to a paid geocoder (see README, "Third-party services").
