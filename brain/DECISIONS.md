# Decisions

Choices that are settled. **Don't reverse one unless the human asks you to.**
If you think one is wrong, say so to the human and leave the code alone.

Add new ones at the bottom: next number, date, who, what, and why. To retire
one, don't delete it: mark it _Superseded by #N_ and add the new one.

---

### 1. Booking.com is links only; we don't automate their checkout
_2026-08-18 · Claude_

Booking.com has no public API for reserving on someone's behalf. Their Demand
API needs partner accreditation, and scripting their checkout breaks their
terms and breaks often. Search mode hands the user a pre-filled link instead.

### 2. Providers share one interface
_2026-08-18 · Claude_

`DeepLinkProvider`, `DemandApiProvider` and `RateHawkProvider` all implement
`HotelProvider` (`bot/providers/base.py`). The bot picks one at startup from
which credentials are set, and falls back to deep links if a live API errors,
so a user's request never fails just because a backend is down.

### 3. Geocoding with Nominatim + Overpass
_2026-08-18 · Claude_

Free and keyless, which keeps search mode zero-setup. Known cost: rate limits
and a required real `User-Agent`. Revisit only if usage grows.

### 4. RateHawk (ETG API v3) is the booking backend
_2026-08-21 · Claude_

RateHawk sells exactly this as a B2B product: bookings settle against an
agency deposit or credit line. That means no card details ever pass through
the bot, which is what makes automated payment acceptable at all.

### 5. Deposit only — never card data
_2026-08-21 · Claude_

Any rate that needs credit card data is refused rather than booked. No
card-shaped field may appear in any request; `tests/test_ratehawk.py` checks it.

### 6. Cautious defaults
_2026-08-21 · Claude_

Dry run on, confirmation tap required, `MAX_BOOKING_AMOUNT=500`, price
re-validated before paying with a 2% tolerance, refundable rates preferred.
The bot spends real money from one message; the operator loosens these
deliberately, an AI never does on its own.

### 7. All money-moving code lives in `bot/booking.py`
_2026-08-21 · Claude_

One place to audit. `partner_order_id` is generated once per attempt and
reused on retries so a network failure can't produce two reservations.

### 8. "N days" counts from today
_2026-08-21 · Claude_

"3 days" means check in today for three nights, matching how people phrase
it. `DEFAULT_CHECKIN_OFFSET_DAYS=1` switches the default to tomorrow.

### 9. One brain for every AI: `AGENTS.md` + `brain/`
_2026-12-08 · Claude Code_

Several AIs work on this repo in turn. `AGENTS.md` is the only instruction
file; tool-specific files (`CLAUDE.md`, `GEMINI.md`,
`.github/copilot-instructions.md`, `.aider.conf.yml`) just point to it, so
instructions can't drift apart. Shared memory is plain markdown in git
(`brain/STATUS.md`, `DECISIONS.md`, `LOG.md`) because every AI can read and
write markdown, and git carries it between machines and cloud sessions.
