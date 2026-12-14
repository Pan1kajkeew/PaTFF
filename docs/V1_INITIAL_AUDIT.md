# V1 Engineering Audit — Core Infrastructure, Public Catalog, Consent and Campaign Lifecycle

**Audit date:** 2026-12-14  
**Repository:** Pan1kajkeew/PaTFF  
**Branch:** fix/v1-invite-lifecycle-ci-20261214 (follow-up to PR #1)  
**Pull request:** #1 — V1 core infrastructure (open, Draft)  
**Follow-up branch:** fix/v1-invite-lifecycle-ci-20261214  
**Latest full CI validation:** run 49185008248 on commit 637d1ac73b0ebc3dd7f4b01c4bed3ab2abb4f846  
**Result:** PASS — Python 3.12 compile, Ruff, and **160 pytest tests** passed. Read-only Telegram smoke run 49184870683 also passed on the same application-code state: Bot API accepted the configured token and one positive numeric administrator ID was validated. This smoke test does not verify incoming updates, command routing or sustained polling.

The consent ledger contract remains documented in docs/CONSENT_LEDGER.md. README and architecture documentation now describe the campaign lifecycle separately from the still-disabled delivery path.

## Scope reviewed

- Application startup, aiogram router registration and lifecycle cleanup
- Pydantic settings and strict numeric administrator ID validation
- Async SQLAlchemy engine, SQLite pragmas and Alembic migrations
- Community model, source provenance and verification metadata
- Admin ID filter and dispatcher-level command routing
- Campaign lifecycle service, destination-rights verification, admin commands and migration
- Public community catalog service, canonical public URL validation, filters and pagination
- Admin catalog commands and atomic audit logging
- Append-only, purpose-specific consent event schema and migration
- Consent grant/revocation service and private-chat user workflow
- Consent handler privacy restrictions and handler/domain tests
- GitHub Actions compile, lint and pytest workflow

## Implemented and verified

| Area | Implementation | Evidence / result |
|---|---|---|
| Async SQLAlchemy | Declared the asyncio extra so the required greenlet dependency is installed. | CI passed after the dependency correction. |
| Admin configuration | Positive numeric Telegram IDs are parsed strictly at Settings construction; malformed entries fail closed. | Configuration tests pass; an empty allowlist denies everyone. |
| Admin authorization | /admin and catalog commands check the sender's numeric Telegram ID; missing sender and non-admin users are denied. | Dispatcher tests cover admin, non-admin, sender-less updates and denied catalog commands. Not a live Telegram test. |
| Application lifecycle | Async engine, startup Alembic upgrade, router registration, Bot session closure and engine disposal. | Compile, handler and database tests pass. |
| SQLite reliability | Foreign keys enabled, 5-second busy timeout, FULL synchronous mode and WAL for file-backed databases. | Database tests verify foreign-key activation and migrations. |
| Community provenance | Migration adds source reference, verification evidence/status and required updated_at, backfilled from created_at. | Tests preserve existing catalog rows and verify migration upgrade/downgrade/re-upgrade. |
| Community catalog | Stores public title/URL/type, language/category/description and source provenance. URLs normalize to canonical HTTPS t.me links. | Tests cover accepted aliases, malformed/private links, duplicate URLs and invalid domain values. |
| Verification lifecycle | New records start pending; verified/rejected decisions require public evidence. Reopening to pending clears prior evidence/timestamp. | Transition and evidence-validation tests pass. |
| Catalog query | Stable pagination and filters by verification status, type, category and language. | Domain tests cover query filters and pagination. Admin list exposes status filters and pages. |
| Admin catalog workflow | /community_add, /community_list [status] [page], /community_verify ID STATUS [PUBLIC_EVIDENCE_URL]. | Handler and dispatcher tests cover create/list/verify paths, HTML escaping, private invite rejection and denial to non-admins. |
| Catalog audit trail | Successful create/verification changes write actor, action and target record ID in the same transaction. | Tests verify successful events and that invalid transitions do not write audit events. |
| Consent ledger | consent_events is append-only with explicit granted/revoked events, purpose, notice version, source and timestamp. | Service tests cover grant, revoke, regrant, idempotency, purpose isolation and transaction rollback. |
| Legacy consent migration | Existing consent_records are preserved and copied to grant/revoke history. Preflight rejects invalid legacy IDs or purposes before migration proceeds. | Migration tests verify backfill, preservation, and failure without modifying legacy data. |
| Ledger immutability | DB constraints restrict event type, user ID and supported purposes; triggers reject UPDATE/DELETE. Downgrade refuses to drop non-empty consent history. | Direct DB mutation and downgrade-protection tests pass. |
| Consent user workflow | /consent displays each purpose separately. A notice is shown before a separate I agree action. Withdrawal appends a revoke event. | Handler tests verify no event from menu/notice, grant only from explicit callback, revocation and idempotency. |
| Consent privacy | Consent menu and all notice/grant/revoke callbacks are restricted to private chats. | Tests verify group chat cannot view consent status/notices or grant/revoke. |
| User discoverability | /help includes /consent. /start does not implicitly grant consent. | Handler tests pass. |
| Campaign lifecycle | Draft/active/paused/archived state machine; draft creation; listing; pause/archive; activation and resume require a fresh destination permission proof. | Service, migration, handler and dispatcher tests are included in the 143-test exact-HEAD CI pass. |
| Campaign destination security | Negative group/channel target IDs; Telegram `get_chat` type check; operator and bot creator/admin checks; bot invite permission; UTC proof timestamp with a five-minute maximum age. | Failed checks leave campaign status and audit log unchanged; activation creates no message or invite link. |
| Campaign audit and transaction boundary | Telegram permission checks run before the DB write transaction; the campaign is reloaded before transition; audit is written only on an actual status change. | Handler tests cover draft creation, activation success/failure, pause, archive and zero send/invite API calls. |
| Campaign migration | Revision `0004_campaign_lifecycle` backfills `updated_at`, preserves eligible legacy drafts, blocks unsafe legacy rows and refuses destructive downgrade with campaign rows. | Migration tests verify preservation, fail-closed preflight and downgrade protection. |
| CI coverage | Compile and Ruff checks include migrations/, not only app/ and tests/. | Exact-HEAD push and PR CI runs passed. |

## Current administrator command contract

- /admin — shows enabled administrator functions.
- /community_add TYPE | PUBLIC_URL | TITLE | CATEGORY | LANGUAGE | DESCRIPTION — manually creates public metadata in pending.
- /community_list [pending|verified|rejected] [PAGE] — pages catalog records.
- /community_verify ID verified|rejected PUBLIC_EVIDENCE_URL — records an evidence-backed decision.
- /community_verify ID pending — reopens a record and clears prior decision evidence.
- /campaign_create NAME | NEGATIVE_GROUP_OR_CHANNEL_ID — creates a draft; no Telegram outreach.
- /campaigns [draft|active|paused|archived] [PAGE] — lists campaign metadata.
- /campaign_activate ID — verifies destination permissions and changes state only.
- /campaign_pause ID — pauses an active campaign.
- /campaign_archive ID — archives a draft, active or paused campaign; archived is terminal.
- /invite_create CAMPAIGN_ID | NAME | [EXPIRY_HOURS] — creates an expiring join-request link for an active campaign.
- /invite_list CAMPAIGN_ID [PAGE] — lists campaign-scoped links and their calculated status.
- /invite_revoke LINK_ID — revokes one link created by this bot.

The catalog stores public community metadata only. It does not collect participants, personal profiles, phone numbers, member counts or inferred demographic attributes. Creating a catalog record does not contact the community or its users.

## Current user consent contract

- /consent — opens the user's consent settings in a private chat.
- The user must open the notice for a specific purpose.
- The event is created only after the separate I agree callback.
- Campaign updates and interest segmentation are independent purposes.
- Repeating the same active grant does not create duplicate history.
- Withdrawal appends a revoke event and makes the purpose inactive.
- Viewing /start, /help, the menu or notice does not grant consent.

The latest event per user/purpose defines current state. Future campaign delivery must query that state immediately before processing or sending; a campaign record by itself is never permission to contact an individual.

## Data migration and integrity notes

Alembic revision 0003_consent_event_ledger:
- validates legacy rows for a positive numeric Telegram ID and a supported purpose before creating the new ledger;
- aborts on invalid legacy rows without changing the existing consent_records table;
- copies a historical grant and optional revocation into the new append-only event table;
- leaves the legacy table intact as migration evidence;
- uses database triggers to reject UPDATE/DELETE;
- refuses downgrade while any consent events exist, because deleting that history would violate the product's audit requirements.

The supported V1 consent purposes are campaign_updates and interest_segmentation. Adding a new purpose requires coordinated changes to the service, notice text/version, model/database constraints and tests.

## Campaign lifecycle implementation (management scope)

Campaign lifecycle commands are implemented, but message delivery is not. The state machine is `draft → active → paused → active` with archive transitions from draft/active/paused; archived is terminal. A campaign's active state is metadata only and never schedules or triggers a send.

Activation and resumption require a fresh Bot API check: the destination must be a group/supergroup/channel; the acting administrator and bot must be creator/administrator; an administrator bot must have `can_invite_users`. The proof is recorded with operator ID and UTC timestamp and expires after five minutes. Telegram calls are performed before the DB write transaction; the campaign is reloaded and revalidated in the transaction. Only actual status changes create audit events.

Migration `0004_campaign_lifecycle` enforces a negative target ID, supported states, paired proof fields and a proof requirement for active rows. It refuses to migrate legacy campaigns that cannot be safely proven (including prior active rows without proof), while preserving their original data for manual review. Downgrade is refused while campaign records exist.

No campaign send path, user-level audience selection, delivery outcome store, or user-level consent gate exists yet. The invite-link lifecycle is implemented separately from delivery: administrators can create expiring join-request links for active campaigns, list links, revoke individual links, and pause/archive campaigns with link revocation. The future delivery path must query the current append-only consent state for the exact purpose immediately before each individual operation. Destination administrator rights are not a substitute for user consent.

## Privacy and production boundaries

No live Telegram /admin, /community_*, /consent or /invite_* incoming-update test has been completed. Telegram smoke run 49184870683 confirmed token acceptance and numeric administrator configuration only; it did not test message routing or continuous polling.

The consent mechanism is implemented, but the campaign send path is not. Therefore:
- no campaign delivery is enabled by this stage;
- no code should interpret public community membership as individual consent;
- no campaign may send until its purpose is mapped to a current active consent check;
- revocation must be enforced by that future send path, not just displayed in the UI;
- the operator identity, complete privacy notice, recipients, retention/deletion period and contact route still need product-owner decisions before campaign launch.

## Remaining acceptance work

- [x] Core configuration and strict admin allowlist
- [x] Async DB lifecycle and Alembic baseline
- [x] Public catalog metadata, provenance and evidence-backed verification
- [x] Admin-only catalog create/list/verify commands and audit logging
- [x] Append-only purpose-specific consent ledger
- [x] Legacy consent migration with preflight and preservation
- [x] User consent UI with separate grant and withdrawal
- [x] Private-chat restriction for consent controls
- [x] 160 tests, Ruff and compile verification on commit 637d1ac73b0ebc3dd7f4b01c4bed3ab2abb4f846 (CI run 49185008248)
- [x] Exact-HEAD CI verification of latest documentation commit
- [x] Read-only Telegram getMe smoke test and administrator-ID validation (run 49184870683)
- [ ] Live Telegram command/update and sustained-polling test
- [ ] Automated public-source discovery adapters with source-specific rate and terms controls
- [ ] User-declared interest collection and preference editing
- [x] Campaign lifecycle and transition rules, with destination permission checks
- [ ] Mandatory consent gate on every individual delivery/processing path
- [x] Invite-link lifecycle for operator-administered destinations only (service, migration and campaign-stop retry tests; 160-test CI pass)
- [ ] Attribution limited to Telegram-observable join/request events
- [ ] Aggregate analytics, retention automation, backup/restore and production monitoring
- [ ] Final operator identity, privacy notice and retention/contact details before campaign launch

## Audit conclusion

The branch has passed CI for its infrastructure, metadata-only public community catalog, private-chat purpose-specific consent ledger, and admin campaign lifecycle with destination-permission checks. It is not yet a production-ready audience management service: delivery, current-consent enforcement at each delivery operation, attribution, aggregate analytics, retention and production operations remain outstanding. Campaign activation is a metadata state change only.
