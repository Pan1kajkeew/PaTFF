# Architecture — V1

## Business and privacy invariants

1. Audience acquisition is consent-first and purpose-specific.
2. The catalog contains public community metadata only.
3. No third-party member-list harvesting, phone extraction, demographic inference or hidden profiling.
4. No unsolicited messages, hidden additions or attempts to bypass Telegram restrictions.
5. Telegram operations are limited to documented Bot API capabilities for destinations administered by the operator.
6. Secrets and Telegram session material are never committed to source control.
7. Current consent must be checked at the point of any future processing or delivery, not only when a campaign is created.

## Components

- **Bot interface (aiogram):** general commands, user consent controls and administrator catalog commands.
- **Application services:** public community catalog, purpose-specific consent, permission-verified campaign lifecycle (metadata only) and aggregate reporting.
- **Persistence:** SQLAlchemy async; SQLite for local V1. Alembic owns schema versioning and startup applies committed migrations.
- **Telegram adapter:** Bot API. Operations on destination groups/channels are restricted to chats the operator administers and where the bot has the required rights.
- **Observability:** structured logs, health checks, append-only consent events, audit events and CI.
- **Background jobs:** deferred until there is a measured need; no unsolicited messaging scheduler.

## Public community catalog

The catalog stores only public channel/group metadata: title, canonical public URL, community type, declared language/category, public description, source/provenance reference and verification evidence. A new record starts in `pending`.

Only public `t.me/<username>` or `telegram.me/<username>` links are accepted. Private invite hashes, `joinchat` links, private chat identifiers, message links and arbitrary external hosts are rejected. URL aliases are normalized to a canonical HTTPS `t.me` URL before uniqueness checks.

Verification is evidence-backed:
- `pending → verified` requires a public evidence URL.
- `pending → rejected` requires a public evidence URL.
- `verified/rejected → pending` reopens a record for review and clears the previous decision evidence.
- Repeating the current decision is allowed to refresh its evidence/timestamp.

The service provides deterministic pagination and filters by community type, verification status, category and language. It does not collect member lists, personal profiles, phone numbers, member counts or inferred demographic attributes. Creating a catalog record does not contact the community or its users. The caller owns the database transaction; the service flushes but does not commit.

### Admin catalog workflow

The admin router exposes:
- `/community_add TYPE | PUBLIC_URL | TITLE | CATEGORY | LANGUAGE | DESCRIPTION`
- `/community_list [pending|verified|rejected] [PAGE]`
- `/community_verify ID verified|rejected PUBLIC_EVIDENCE_URL`
- `/community_verify ID pending`

Catalog creation is manual and administrator-only. New records start pending. Verification or rejection requires a public evidence URL; reopening a record to pending clears prior evidence. Successful creation and verification changes write an `AuditLog` event in the same database transaction. Invalid input or failed transitions must not create an audit event or partially change the catalog.

The command output escapes dynamic HTML and caps list responses below Telegram's message limit. These commands do not message community owners or members, create invite links, scrape participants or infer user characteristics.

## Consent ledger and user workflow

Consent is represented by an append-only event ledger, not by overwriting a single row. Each event records the Telegram user ID, one supported purpose, event type (`granted` or `revoked`), notice version, source and timestamp. The supported V1 purposes are:
- `campaign_updates` — permission for campaign-related messages from this operator.
- `interest_segmentation` — permission to use interests explicitly supplied by the user for topic segmentation.

The current state for a user/purpose pair is determined by the most recently appended event. A grant for one purpose does not grant another. Repeated grants for an already active notice version are idempotent. A withdrawal appends a `revoked` event; it does not rewrite or delete the original grant. Re-granting later appends another grant event.

User workflow:
1. The user opens a private chat with the bot and sends `/consent`.
2. The bot shows the status of each purpose separately.
3. The user opens that purpose's notice and sees its version and scope.
4. Consent is recorded only after the user separately presses `I agree`.
5. An active purpose can be withdrawn from the consent menu. Group-chat menus and callbacks are rejected to prevent disclosure of personal consent status.

`/start`, `/help`, viewing the consent menu and reading a notice do not create a consent event. Callback handling uses the clicking user's Telegram ID; it does not accept a user ID supplied in callback data.

The database constrains event types, positive Telegram IDs and supported purposes. Database triggers reject UPDATE and DELETE on the consent ledger. Migration `0003` first validates legacy rows; if any row contains an invalid user ID or unsupported purpose, migration stops before creating the new ledger so an operator can review the untouched legacy table. Valid legacy records are copied into grant/revoke events while `consent_records` remains intact. Downgrade is refused once ledger events exist because dropping them would destroy consent history. SQLite and PostgreSQL are the supported dialects for the append-only enforcement.

## Operator-approved public feed discovery

The discovery adapter consumes RSS/Atom directory feeds only. An administrator registers a feed through the bot, but registration succeeds only when its exact HTTPS hostname is present in `DISCOVERY_ALLOWED_HOSTS`. An empty allowlist disables registration. The adapter does not follow redirects, uses a DNS resolver that rejects non-global addresses, bounds the request to ten seconds and one MiB, rejects XML DTD/entity declarations, and imports only links accepted by the public Telegram URL canonicalizer. Every imported community starts as `pending` and must pass the existing evidence-backed human verification flow.

When the exact-host allowlist is non-empty, a background scheduler scans enabled sources once at startup and then at the configured interval (300–604800 seconds; default six hours). Administrators can also trigger a manual scan and enable/disable individual sources. With an empty allowlist the scheduler does not start. No default provider or directory is assumed. The Telegram Bot API does not expose a global search endpoint, so this adapter is not represented as universal Telegram discovery.

## User-declared interests and aggregate segmentation

Interests are collected only through private-chat commands from the Telegram account that owns the data. The user must have active `interest_segmentation` consent before adding, listing or removing interests. The bot stores only the exact topic text supplied by the user and a normalized key used for deduplication. No interest is inferred from group membership, usernames, messages, profile fields or behavior.

A user can add up to ten topics, each 1–64 characters. Removing the purpose-specific consent appends the normal immutable revocation event and deletes that user's stored interests in the same transaction. Revoked users are excluded by deletion and by the mandatory latest-event consent check.

Administrator segmentation output is aggregate-only. It groups explicit topics for users whose latest `interest_segmentation` ledger event is `granted`; it never returns Telegram IDs or user-level rows. A minimum cohort size of five distinct users is enforced in the service, not just in the command. Topics below the threshold are suppressed. This is a basic privacy threshold, not a guarantee against all inference attacks; operators must avoid combining reports to isolate individuals.

## Campaign lifecycle — management only, no delivery

Campaign records are operational metadata. Their lifecycle status is not a send instruction and does not create permission to contact anyone.

The V1 lifecycle is:
- `draft → active`: allowed only after a fresh Telegram destination-rights check.
- `draft → archived`: allowed.
- `active → paused` or `active → archived`: allowed.
- `paused → active`: requires a new destination-rights check.
- `paused → archived`: allowed.
- `archived`: terminal; it cannot be reactivated.

Campaign creation accepts a positive-length name and a negative Telegram group/channel chat ID, and creates a `draft`. It does not call Telegram, send messages or create invite links. The database enforces negative target IDs, the supported state set, paired permission-proof fields and the rule that an `active` row must contain a verifier ID and verification timestamp.

Before activation, the bot checks the target with `get_chat`, confirms that it is a group, supergroup or channel, and calls `get_chat_member` for both the acting administrator and the bot. Both must be creator/administrator; if the bot is an administrator, it must have `can_invite_users`. Any Telegram API verification failure is fail-closed. The resulting proof is timestamped in UTC, expires after five minutes, and records the operator's numeric Telegram ID. Reactivation repeats the full check.

External Telegram calls happen before the database write transaction. The handler then reloads the campaign inside the transaction, applies the state transition and writes an audit event only when the status actually changes. Invalid transitions and failed permission checks do not produce a successful state update. The commands are admin-only:
- `/campaign_create NAME | NEGATIVE_GROUP_OR_CHANNEL_ID`
- `/campaigns [draft|active|paused|archived] [PAGE]`
- `/campaign_activate ID`
- `/campaign_pause ID`
- `/campaign_archive ID`

Migration `0004_campaign_lifecycle` preserves eligible legacy draft rows and backfills `updated_at` from `created_at`. It stops before modifying campaign rows if legacy rows have a non-group target, an unsupported state or an old `active` state without permission proof. Downgrade is refused while campaign rows exist, avoiding silent loss of the new lifecycle and verification record.

### Future delivery enforcement boundary

Campaign message delivery remains unimplemented and disabled. No message may be sent merely because a person is present in a public community, because a campaign exists, or because its status is `active`. Before any future send or user-level processing path is enabled, it must:
- bind each campaign to one explicit consent purpose;
- check the user's current active consent immediately before each individual operation;
- stop processing that purpose after a revocation;
- write auditable delivery outcomes;
- report only Telegram-observable attribution events and never infer clicks from link creation.

A campaign's destination permission proof is not user consent. Consent status is not proof of consent to unrelated purposes, third-party messages or unrelated campaigns.

## Data flow

Permitted public community metadata is normalized into the community catalog. Users separately provide interests and purpose-specific consent. Only declared interests may be used for future opt-in segmentation. Join requests and membership updates may be attributed to campaign links only where Telegram exposes the relevant event. Aggregate reports must distinguish confirmed join events from unknown or unavailable measurements; link creation is not a click metric.

## Pre-launch requirements still open

The current notice text and event ledger implement the V1 consent mechanism, but they do not replace the operator's complete privacy information. Before campaigns are activated, the product owner must finalize and disclose the responsible operator identity, data purposes and fields, recipients, retention/deletion periods, withdrawal/contact route and any applicable legal basis. Until then, campaign delivery stays disabled.

## Current acceptance boundary

The branch now provides a public-only catalog, allowlisted RSS/Atom ingestion, purpose-specific append-only consent, user-declared interests, thresholded aggregate topic counts, campaign lifecycle and invite-link management. Still open: join-request/join-confirmation attribution, conversion analytics, consent-aware campaign delivery, retention automation, backup/restore, production monitoring, live command-routing tests and deployment validation. An active campaign remains metadata only; it does not send messages. The system is not yet a production-ready audience management service.
