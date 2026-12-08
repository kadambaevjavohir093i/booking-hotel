# Hotel booking Telegram bot

Send the bot an address and how many days. With RateHawk credentials it finds a
room, books it and pays for it. Without them it runs in search mode and sends
you Booking.com links with your dates and guests pre-filled.

```
You:  Amir Temur ko'chasi 15, Tashkent, 3 days, 2 beds

Bot:  🏨 Hyatt Regency Tashkent
      🛏 Twin Room, 2 Beds
      📅 Fri 21 Aug → Mon 24 Aug (3 nights)
      👤 2 guests · 1 room

      💰 132.00 USD total
      ↩️ free cancellation until 2026-08-21T18:00

      Confirming charges your RateHawk deposit balance.
      [ ✅ Confirm & pay ]   [ ❌ Cancel ]

You:  *taps confirm*

Bot:  ✅ Booked and paid

      🏨 Hyatt Regency Tashkent
      📅 2026-08-21 → 2026-08-24
      💰 132.00 USD charged to your deposit
      🔖 Reference: 42b4b1ce-e21a-4a1a-bad7-f73501521559
      🏷 Hotel confirmation: RH-77120933
```

## Two modes

| | Search mode (no credentials) | Booking mode (RateHawk) |
|---|---|---|
| Finds hotels | ✅ | ✅ |
| Live prices and availability | ❌ | ✅ |
| Completes the reservation | ❌ | ✅ |
| Pays | ❌ | ✅ from your deposit balance |
| Cancels | ❌ | ✅ `/cancel_order` |

The bot picks its mode at startup from whether `RATEHAWK_KEY_ID` and
`RATEHAWK_KEY` are set, and the startup log says which one is active.

## Why RateHawk and not Booking.com

Booking.com has no public API for reserving a room on someone's behalf — their
Demand API is gated behind partner accreditation, and scripting their checkout
to type in a card violates their terms and breaks constantly. RateHawk
(Emerging Travel Group) sells exactly this as a product: a B2B API where
bookings settle against your agency deposit or credit line. **No card details
ever pass through the bot**, which is what makes automated payment safe here
and not on Booking.com.

You need a RateHawk B2B contract to get credentials. They issue sandbox keys
with a test hotel so you can exercise the whole flow before spending anything.

## Safety rails

An automated booking bot spends real money on a one-line message, so the
defaults are deliberately cautious:

- **`RATEHAWK_DRY_RUN=true` by default.** The bot walks the entire flow —
  search, prebook, booking form — and stops immediately before the paying call.
  Start here and confirm everything looks right.
- **Confirmation tap required.** Every booking shows hotel, room, total price
  and cancellation policy, and waits. Set `AUTO_CONFIRM=true` for true zero-tap
  booking once you trust it.
- **`MAX_BOOKING_AMOUNT`** (default 500) refuses anything more expensive,
  whatever the user taps.
- **Price re-validation.** The rate is re-checked immediately before payment; if
  it moved more than `RATEHAWK_PRICE_TOLERANCE` above the quote, the booking is
  abandoned rather than paid at the new price.
- **Refundable preferred.** Given the choice the bot books a room that can still
  be cancelled for free, even when a non-refundable one is cheaper.
- **Deposit only.** Any rate that would require credit card data is refused
  rather than booked.
- **One reservation per attempt.** `partner_order_id` is generated once and
  reused, so a network retry cannot double-book.
- Quotes expire after 10 minutes, and only the user who asked can tap confirm.

## Original search mode

Without RateHawk credentials the bot finds the properties that are actually at
that address and replies with Booking.com links that already have your dates,
rooms and guest count filled in.

```
You:  Hilton Garden Inn, 780 Mission St San Francisco, 3 nights, 2 beds

Bot:  🔎 Hilton Garden Inn, 780 Mission St San Francisco
      📅 Wed 19 Aug 2026 → Sat 22 Aug 2026  (3 nights)
      🛏 2 beds · 1 room

      Options near that address:

      1. Hotel Zetta San Francisco
         ⭐⭐⭐⭐ · 240 m away
      2. Park Central San Francisco
         ⭐⭐⭐⭐ · 310 m away
      ...
      [ 1. Hotel Zetta San Francisco        ]  ← opens Booking.com, ready to pay
      [ 🔍 See all results on Booking.com   ]
```

## Quick start

```bash
git clone https://github.com/kadambaevjavohir093i/booking-hotel
cd booking-hotel

python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

cp .env.example .env        # then put your @BotFather token in it
python -m bot
```

With Docker:

```bash
cp .env.example .env
docker compose up -d --build
```

### Booking for real

1. Get RateHawk B2B credentials and put them in `.env`.
2. Leave `RATEHAWK_DRY_RUN=true` and run `/setup`, then send an address. You
   will see the whole flow run and stop before payment.
3. When you are satisfied, set `RATEHAWK_DRY_RUN=false`.

### Getting a bot token

1. Open [@BotFather](https://t.me/BotFather) in Telegram.
2. Send `/newbot`, pick a name and a username.
3. Copy the token into `TELEGRAM_BOT_TOKEN` in your `.env`.

## Talking to the bot

One message is enough. Include the address, the number of nights and the number
of beds, in any order:

```
Radisson Blu, Tashkent, 3 nights, 2 beds
Amir Temur ko'chasi 15, Toshkent, 4 kun, 2 krovat
ул. Пушкина 10, Москва, 2 ночи, 1 кровать, с 12 сентября
Marriott Marquis, 780 Mission St, 3 nights, 2 beds, from 12 Sept
Grand Hotel Vienna, 2 nights, 4 beds, 2 rooms, tomorrow
```

English, Russian and Uzbek number words are all recognised. Anything you leave
out gets a default: **check-in tomorrow, 1 night, 1 bed**.

Days count **from today** unless you name a date, so "3 days" means checking in
today for three nights. Change that with `DEFAULT_CHECKIN_OFFSET_DAYS=1`.

| Command | What it does |
|---------|--------------|
| `/start` | Welcome message and examples |
| `/setup` | Who the reservation is for — name, email, phone (booking mode) |
| `/book` | Step-by-step: address → nights → beds |
| `/orders` | Your bookings and their references (booking mode) |
| `/cancel_order <ref>` | Cancel a booking (booking mode) |
| `/history` | Your last five searches |
| `/forget` | Delete your stored guest profile |
| `/help` | How to phrase a request, and the current limits |
| `/cancel` | Abandon a step-by-step flow |

`/setup` is required once before the bot can book: RateHawk needs a guest name
matching the travel document, plus an email and phone for the voucher. It is
stored in your own SQLite file and nowhere else.

## Configuration

Every setting is an environment variable; see `.env.example`.

| Variable                      | Default            | Purpose                                       |
|-------------------------------|--------------------|-----------------------------------------------|
| `TELEGRAM_BOT_TOKEN`          | —  (**required**)  | Token from @BotFather                         |
| `DEFAULT_CURRENCY`            | `USD`              | Currency used in search links and prices      |
| `DEFAULT_LANGUAGE`            | `en-gb`            | Booking.com locale                            |
| `MAX_RESULTS`                 | `5`                | How many hotels to list per reply             |
| `DATABASE_PATH`               | `data/bookings.db` | SQLite file for the search log                |
| `ALLOWED_USER_IDS`            | empty (everyone)   | Comma-separated Telegram user ids             |
| `BOOKING_AFFILIATE_ID`        | unset              | Tags outgoing links with an affiliate `aid`   |
| `BOOKING_DEMAND_API_KEY`      | unset              | Demand API key (partner accreditation needed) |
| `BOOKING_DEMAND_AFFILIATE_ID` | unset              | Demand API affiliate id                       |
| `RATEHAWK_KEY_ID` / `RATEHAWK_KEY` | unset       | RateHawk B2B credentials — enables booking    |
| `RATEHAWK_API_URL`            | production         | Point at the sandbox to test safely           |
| `RATEHAWK_RESIDENCY`          | `gb`               | Guest residency, affects sellable rates       |
| `RATEHAWK_DRY_RUN`            | `true`             | Stop before the paying call                   |
| `AUTO_CONFIRM`                | `false`            | Book with no confirmation tap                 |
| `MAX_BOOKING_AMOUNT`          | `500`              | Refuse bookings above this                    |
| `RATEHAWK_PRICE_TOLERANCE`    | `0.02`             | Abandon if the price moved more than this     |
| `RATEHAWK_PREFER_REFUNDABLE`  | `true`             | Prefer free-cancellation rates                |
| `DEFAULT_CHECKIN_OFFSET_DAYS` | `0`                | 0 = "3 days" starts today                     |

## How it works

```
Telegram message
      │
      ▼
bot/parsing.py      pull address, nights, beds, rooms, check-in date out of free text
      │
      ▼
bot/geocode.py      address → coordinates (Nominatim), then hotels around that
      │             point (Overpass / OpenStreetMap)
      ▼
bot/providers/      RateHawkProvider  → live rates, and the API that can book
                    DeepLinkProvider  → Booking.com URLs with dates + guests pre-filled
                    DemandApiProvider → live Booking.com API results (partners only)
      │
      ▼
bot/booking.py      prebook → form → pay from deposit → poll → confirmed order
bot/booking_flow.py the confirm gate, the quote it holds, the spend limit
bot/handlers.py     commands, /setup, inline keyboards
bot/storage.py      searches, guest profile and orders in SQLite
```

### The booking sequence

```
search/serp/geo/                  rates near the geocoded address
hotel/prebook/                    re-validate price, get a fresh book_hash
hotel/order/booking/form/         order_id, item_id, payment_types
hotel/order/booking/finish/       guests + payment_type=deposit  ← money moves
hotel/order/booking/finish/status/  poll until it leaves "processing"
hotel/order/cancel/               /cancel_order
```

Endpoint paths and payload shapes follow ETG's public API v3 documentation.
Verify them against your partner docs and the sandbox before going live.

The two providers share one interface (`bot/providers/base.py`), so the bot
picks `DemandApiProvider` when both Demand API variables are set and
`DeepLinkProvider` otherwise. If the Demand API errors out at runtime, the
search falls back to deep links rather than failing the user's request. The same
applies further down: if geocoding fails you still get a working area search, and
if no hotels are mapped at that address the radius widens once before giving up.

### Using the Demand API

Booking.com issues Demand API credentials only to accredited partners, after a
partner agreement and a certification pass. If you have them, set
`BOOKING_DEMAND_API_KEY` and `BOOKING_DEMAND_AFFILIATE_ID` and restart — the log
line at startup tells you which backend is active.

Note that `bot/providers/demand_api.py` implements **search only**. Order
creation carries the guest's payment details and is restricted to accredited
partners; it is not implemented here.

## Development

```bash
pip install -r requirements-dev.txt
pytest
```

96 tests, all offline. The 79 bot tests run against a mocked transport so
none of them spend money; the rest check the AI brain (below). Beyond
parsing and link building they pin down the things that must not be wrong:
that a price increase aborts *before* the paying call, that a card-requiring
rate is refused, that dry run never reaches `finish`, that status polling stops
instead of hanging, that a failed booking is reported rather than silently
confirmed, that `partner_order_id` reuse makes retries idempotent, and that no
card-shaped field appears anywhere in an outgoing request.

```
bot/
  __main__.py    entry point, wiring, graceful shutdown
  config.py      environment → Settings
  parsing.py     free-form message → BookingRequest
  geocode.py     Nominatim + Overpass lookups
  formatting.py  Telegram HTML rendering
  handlers.py    commands, /book conversation, inline keyboards
  storage.py     SQLite search log
  booking.py     the paying flow, price checks, dry run
  booking_flow.py Telegram side: quotes, confirm gate, spend limit
  providers/
    base.py      SearchQuery / Hotel / SearchResult, provider protocol
    deeplink.py  default, no credentials needed
    demand_api.py Booking.com Demand API v3
    ratehawk.py  RateHawk / ETG API v3 — search, book, pay, cancel
```

## Working on this repo with AI

Several AIs work on this project in turn: Claude, Codex, Gemini, Cursor,
Copilot, chat AIs in the browser. They share one brain: `AGENTS.md` holds the
rules every one of them reads, and `brain/` holds the shared memory (status,
decisions, a log of every session). See [`brain/README.md`](brain/README.md)
for how to use it, including how to hand the project to a chat AI that can't
see the repo.

## Third-party services

- **Nominatim** and **Overpass** (OpenStreetMap) — free, no key, but rate
  limited and expecting a real `User-Agent`. For heavy use, run your own
  instance or switch to a paid geocoder.
- **Booking.com** — links only, unless Demand API credentials are configured.
- **RateHawk / Emerging Travel Group** — requires a B2B contract. Bookings are
  charged to your agency deposit, so keep an eye on the balance: an empty
  deposit surfaces as a failed booking, not a card prompt.
