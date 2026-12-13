# Architecture — initial V1

## Principles

1. Consent-first audience acquisition.
2. Only use documented Telegram capabilities and permitted public community metadata.
3. No third-party member-list harvesting or personal-data enrichment.
4. Keep Bot API responsibilities separate from optional MTProto account operations.
5. Make campaign attribution auditable and based on Telegram invite-link join events.
6. Keep secrets and Telegram session material out of source control.

## Components

- **Bot interface (aiogram):** commands, admin UX, campaign controls.
- **Application services:** public community catalog, voluntary segmentation, consent, campaigns and reporting.
- **Telegram adapters:** Bot API for owned destination groups; optional MTProto adapter only for explicitly permitted account-level workflows.
- **Persistence:** SQLAlchemy async; SQLite for local V1, PostgreSQL for production scale. Alembic owns schema versioning; application startup applies committed migrations.
- **Background jobs:** deferred until there is a measured need; no unsolicited messaging scheduler.
- **Observability:** structured logs, audit events, health checks and CI.

## Public community catalog

The catalog stores only public channel/group metadata: title, canonical public URL, community type, declared language/category, public description, source/provenance reference and verification evidence. A new record starts in `pending`.

Only public `t.me/<username>` or `telegram.me/<username>` links are accepted. Private invite hashes, `joinchat` links, private chat identifiers, message links and arbitrary external hosts are rejected. URL aliases are normalized to a canonical HTTPS `t.me` URL before uniqueness checks.

Verification is evidence-backed:
- `pending → verified` requires a public evidence URL.
- `pending → rejected` requires a public evidence URL.
- `verified/rejected → pending` reopens a record for review and clears the previous decision evidence.
- Repeating the current decision is allowed to refresh its evidence/timestamp.

The service provides deterministic pagination and filters by community type, verification status, category and language. It does not collect member lists, personal profiles, phone numbers, member counts or inferred demographic attributes. Creating a catalog record does not contact the community or its users. The caller owns the database transaction; the service flushes but does not commit.

## Data flow

Public community metadata from permitted discovery sources is normalized into a community catalog. Aggregate metrics and community classifications feed reports. Audience segments are based on declared interests and explicit consent. Campaign links are created for groups administered by the bot; join requests and membership updates are attributed to campaigns where Telegram exposes the relevant event.

## Admin catalog workflow

The existing admin router exposes:
- /community_add TYPE | PUBLIC_URL | TITLE | CATEGORY | LANGUAGE | DESCRIPTION
- /community_list [pending|verified|rejected] [PAGE]
- /community_verify ID verified|rejected PUBLIC_EVIDENCE_URL
- /community_verify ID pending

Catalog creation is manual and administrator-only. New records start pending. Verification or rejection requires a public evidence URL; reopening a record to pending clears prior evidence. Successful creation and verification changes write an AuditLog event in the same database transaction. Invalid input or failed transitions must not create an audit event or partially change the catalog.

The command output escapes dynamic HTML and caps list responses below Telegram's message limit. These commands do not message community owners or members, create invite links, scrape participants or infer user characteristics.

## V1 boundary

The current branch provides configuration, bot startup, database migrations, admin ID filtering, a public-only community catalog service and administrator commands to add/list/review catalog records. Automated source discovery, purpose-specific append-only consent events, campaign lifecycle, invite-link lifecycle and analytics remain separate acceptance stages. No campaign may target or message an individual without applicable recorded consent.
