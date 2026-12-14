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

**V2 — Public Catalog, Consent, User Interests, Segmentation and Feed Discovery (in progress)**

The repository contains the aiogram bot, numeric-ID administrator authorization, async SQLAlchemy/Alembic database bootstrap, and a public-community catalog service with canonical URL validation, source provenance, verification states, pagination and filters. Administrators can use /community_add, /community_list and /community_verify; catalog creation and verification decisions are audited transactionally. The catalog is metadata-only: it does not collect member lists or grant permission to message community users. Public-source discovery now supports operator-approved RSS/Atom feeds over HTTPS; the exact feed hostname must be configured in DISCOVERY_ALLOWED_HOSTS. No feed is enabled by default, and actual campaign delivery remains under development. Users can manage only their own explicitly declared topic interests in private chat after granting the separate interest_segmentation consent; administrators can view aggregate topic counts only when at least five consenting users share a topic. Admin campaign lifecycle management is implemented: campaigns can be created as drafts, listed, activated after checking Telegram destination permissions, paused and archived. Campaign activation changes metadata only; it never sends messages or automatically creates invite links. Administrators can separately create expiring join-request links for active campaigns, list them and revoke them. Pausing or archiving a campaign first blocks new links and revokes existing usable links. The user-controlled /consent flow records separate campaign_updates and interest_segmentation choices in an append-only event ledger; viewing /start, /consent or a notice never grants consent.

User interest commands (private chat, after explicitly granting `interest_segmentation` in `/consent`):

- `/interest_add TOPIC` — add one declared topic (maximum 10).
- `/interests` — list your own topics.
- `/interest_remove TOPIC` — remove one of your topics.

Administrators can use `/segment_counts` for aggregate-only topic counts. Topics are suppressed unless at least five currently consenting users share them. No user IDs or individual profiles are returned.

Public feed discovery commands (administrator only; require an exact hostname in `DISCOVERY_ALLOWED_HOSTS`):

- `/source_add LABEL | HTTPS_FEED_URL` — register an approved RSS/Atom directory feed.\n- `/sources` — list registered feeds and last scan state.\n- `/source_scan ID` — fetch a feed and import public Telegram links as pending catalog records.
- `/source_enable ID` and `/source_disable ID` — enable or disable a registered feed.

The adapter is allowlist-only, HTTPS-only, redirect-disabled, DNS-checked against non-public IP ranges, size/time bounded, rejects XML DTD/entity declarations, and imports only public `t.me` links. It does not crawl arbitrary websites or scrape members. Telegram Bot API has no global public-community search endpoint; this is a constrained directory-feed adapter, not universal Telegram search.

Administrator command examples:

- /community_add channel | https://t.me/examplechannel | Example Channel | technology | ru | Public description
- /community_list pending 1
- /community_verify 12 verified https://directory.example/evidence
- /community_verify 12 pending

A verification or rejection decision requires a public evidence URL. Reopening a record to pending clears the previous decision evidence. These commands do not invite, message or scrape users.

Campaign lifecycle commands (administrator only):

- `/campaign_create NAME | NEGATIVE_GROUP_OR_CHANNEL_ID`
- `/campaigns [draft|active|paused|archived] [PAGE]`
- `/campaign_activate ID`
- `/campaign_pause ID`
- `/campaign_archive ID`

Example: `/campaign_create Spring opt-in | -1001234567890`

Invite-link commands (administrator only):

- `/invite_create CAMPAIGN_ID | NAME | [EXPIRY_HOURS]` — creates an expiring join-request link (72 hours by default).
- `/invite_list CAMPAIGN_ID [PAGE]` — lists links and their active/expired/revoked status.
- `/invite_revoke LINK_ID` — revokes one link created by this bot.

Links are created only for destinations the operator administers. Pause/archive blocks new link persistence, revokes usable links and remains in a retryable stopping state if Telegram cannot confirm revocation. The bot does not distribute links or message users.

The campaign target must be an operator-administered Telegram group, supergroup or channel. Activation checks that the acting operator and the bot are administrators there; the bot must have `can_invite_users` when it is an administrator. The proof is time-limited and checked again when a paused campaign is resumed. Campaign states are workflow metadata only: `active` does not trigger sending, create invite links or imply a user's consent. No campaign delivery is enabled.

## Configure the bot locally

1. Create a bot with [@BotFather](https://t.me/BotFather) using `/newbot`.
2. Copy the bot token from BotFather.
3. Obtain your numeric Telegram user ID (for example, ask [@userinfobot](https://t.me/userinfobot)). **A phone number is not a Telegram user ID and cannot be used for admin authorization.**
4. Copy `.env.example` to a local file named `.env`.
5. Put the token in `BOT_TOKEN` and your numeric Telegram ID in `ADMIN_IDS`.
6. Install and run the project as described below.

Example local `.env`:

```dotenv
BOT_TOKEN=123456789:replace_with_real_botfather_token
ADMIN_IDS=123456789
DATABASE_URL=sqlite+aiosqlite:///./data/audience_manager.db
LOG_LEVEL=INFO
```

The values above are placeholders, not working credentials.

### Important: this repository is public

- **Never paste the real bot token into GitHub files, commits, issues, pull requests or chat messages.**
- Keep the real `.env` file only on the machine where the bot runs. It is excluded by `.gitignore`.
- If a token is ever committed or shared, revoke it immediately through @BotFather and generate a new one.
- GitHub Actions does not need the production bot token for the current unit-test workflow. If a future workflow genuinely needs a secret, use repository Settings → Secrets and variables → Actions.

## Local installation

1. Use Python 3.12+.
2. Create and activate a virtual environment:

   `python -m venv .venv`
   `source .venv/bin/activate`

3. Install:

   `pip install -e ".[dev]"`

4. Copy `.env.example` to `.env` and fill in the local values.
5. Run:

   `python -m app.main`

6. Run tests:

   `pytest -q`

On Windows, activate the virtual environment with `.venv\\Scripts\\activate`.

Never commit `.env`, Telegram session files, tokens, or database files.

## Project structure

- `app/` — application code
- `tests/` — automated tests
- `docs/` — architecture, API capability, security and setup decisions
- `.github/workflows/` — CI

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md), [docs/CONSENT_LEDGER.md](docs/CONSENT_LEDGER.md), [docs/API_CAPABILITIES.md](docs/API_CAPABILITIES.md), and [docs/LOCAL_SETUP.md](docs/LOCAL_SETUP.md).
