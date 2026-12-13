# Telegram Audience Manager

Telegram Audience Manager is a consent-first toolkit for discovering public Telegram communities, analyzing permitted aggregate/community metadata, organizing opt-in audience segments, and measuring voluntary joins through campaign invite links.

## Scope and safeguards

- Discover and catalog public communities using permitted sources and documented API capabilities.
- Do not scrape or export member lists from third-party groups/channels.
- Do not infer a person's age, country, or precise location from usernames, names, photos, or other weak signals.
- Use voluntary profile/interest surveys with clear purpose and consent.
- Use invite links for people who have asked to receive them or otherwise opted in.
- Never automate unsolicited bulk messages or bypass Telegram limits/privacy controls.

## Current milestone

**V1 — Core Infrastructure (in progress)**

Initial repository scaffold, configuration, bot entry point, async database bootstrap, tests, and CI are being established.

## Quick start

1. Use Python 3.12+.
2. Create a virtual environment and install the project:

   `python -m venv .venv`
   `source .venv/bin/activate`
   `pip install -e ".[dev]"`

3. Copy `.env.example` to `.env` and set `BOT_TOKEN`.
4. Run:

   `python -m app.main`

5. Run tests:

   `pytest -q`

Never commit `.env`, Telegram session files, tokens, or database files.

## Project structure

- `app/` — application code
- `tests/` — automated tests
- `docs/` — architecture, API capability and security decisions
- `.github/workflows/` — CI

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) and [docs/API_CAPABILITIES.md](docs/API_CAPABILITIES.md).
