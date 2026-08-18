# Hotel booking Telegram bot

Send the bot a hotel address, how many nights and how many beds. It finds the
properties that are actually at that address and replies with Booking.com links
that already have your dates, rooms and guest count filled in.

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

## What this bot does and does not do

It prepares the booking. **It does not complete the booking for you.**

Booking.com has no public API that lets a third party reserve a room on
someone's behalf. The only sanctioned programmatic access is the
[Demand API](https://developers.booking.com/), which is gated behind an
accredited partner agreement. The alternative — driving booking.com in a
headless browser and typing in your card — breaks their terms of service, breaks
whenever they change a page, and means handing your payment details to a script.
This bot does not do that.

So it goes as far as is legitimate and useful: it understands your request,
resolves the address, finds the real properties there, and hands you a link that
lands on Booking.com with everything pre-filled. You tap once and confirm on
Booking.com. If you have Demand API partner credentials, the bot switches to
live API pricing and availability automatically (see below).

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

| Command    | What it does                                  |
|------------|-----------------------------------------------|
| `/start`   | Welcome message and examples                  |
| `/book`    | Step-by-step: address → nights → beds         |
| `/history` | Your last five searches                       |
| `/help`    | How to phrase a request, and the limits above |
| `/cancel`  | Abandon a step-by-step booking                |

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
bot/providers/      DeepLinkProvider  → Booking.com URLs with dates + guests pre-filled
                    DemandApiProvider → live Booking.com API results (partners only)
      │
      ▼
bot/handlers.py     reply with an inline keyboard, one button per hotel
bot/storage.py      log the request to SQLite
```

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

39 tests cover the message parser (English/Russian/Uzbek, dates, defaults,
clamping), deep-link construction, HTML escaping, and both providers'
end-to-end search flow with the network mocked out.

```
bot/
  __main__.py    entry point, wiring, graceful shutdown
  config.py      environment → Settings
  parsing.py     free-form message → BookingRequest
  geocode.py     Nominatim + Overpass lookups
  formatting.py  Telegram HTML rendering
  handlers.py    commands, /book conversation, inline keyboards
  storage.py     SQLite search log
  providers/
    base.py      SearchQuery / Hotel / SearchResult, provider protocol
    deeplink.py  default, no credentials needed
    demand_api.py Booking.com Demand API v3
```

## Third-party services

- **Nominatim** and **Overpass** (OpenStreetMap) — free, no key, but rate
  limited and expecting a real `User-Agent`. For heavy use, run your own
  instance or switch to a paid geocoder.
- **Booking.com** — links only, unless Demand API credentials are configured.
