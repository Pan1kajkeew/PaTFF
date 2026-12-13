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
- **Application services:** discovery catalog, segmentation, campaigns and reporting.
- **Telegram adapters:** Bot API for owned destination groups; optional MTProto adapter only for permitted account-level workflows.
- **Persistence:** SQLAlchemy async; SQLite for local V1, PostgreSQL for production scale. Alembic owns schema versioning; application startup applies committed migrations.
- **Background jobs:** deferred until there is a measured need; no unsolicited messaging scheduler.
- **Observability:** structured logs, audit events, health checks and CI.

## Data flow

Public community metadata from permitted discovery sources is normalized into a community catalog. Aggregate metrics and community classifications feed reports. Audience segments are based on declared interests and explicit consent. Campaign links are created for groups administered by the bot; join requests and membership updates are attributed to campaigns where Telegram exposes the relevant event.

## V1 boundary

V1 provides configuration, bot startup, database bootstrap, basic command handling and CI. Discovery, consent workflows, campaigns, invite-link lifecycle and dashboard are later milestones.
