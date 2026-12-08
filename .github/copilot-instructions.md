# Instructions for GitHub Copilot

This repo is worked on by several AIs in turn. The shared instructions live in
`AGENTS.md` at the repo root; edit those, not this file.

Before doing anything, read `AGENTS.md` and follow its protocol:

1. Read `brain/STATUS.md`, the newest entries of `brain/LOG.md`, and `brain/DECISIONS.md`.
2. Claim your task in `brain/STATUS.md` before starting it.
3. Before finishing, add a `brain/LOG.md` entry, update `brain/STATUS.md`, and run `pytest`.

Hard rules (details in `AGENTS.md`): never weaken the booking safety defaults,
never add card data to any request, keep all money-moving code in
`bot/booking.py`, and never let tests touch the network.
