# V1 Engineering Audit — Core Infrastructure and Public Community Catalog

**Repository:** Pan1kajkeew/PaTFF  
**Branch:** feature/v1-core-infrastructure  
**Pull request:** #1 — V1 core infrastructure  
**Latest verified HEAD:** a3f8d9b243ac9c57e31c167425d4f9b45ec12276  
**Latest CI run:** 49148662759  
**Current result:** PASS — compileall, Ruff and 94 pytest tests passed on the exact HEAD.

## Scope reviewed

- Application startup, aiogram router registration and lifecycle cleanup
- Pydantic settings and numeric administrator ID validation
- Async SQLAlchemy engine, SQLite pragmas and Alembic migrations
- Community ORM model and provenance/verification schema
- Admin filter, admin command handlers and dispatcher-level routing test
- Public community catalog service, URL normalization, filtering and pagination
- Unit/integration tests and GitHub Actions workflow

## Implemented and verified

| Area | Implementation | Evidence / result |
|---|---|---|
| Async SQLAlchemy | Declared the asyncio extra so the required greenlet dependency is installed. | CI passed after the dependency correction. |
| Admin configuration | Positive numeric Telegram IDs are parsed strictly at Settings construction; malformed entries fail closed. | Configuration and filter tests pass. Empty allowlist denies everyone. |
| Admin authorization | /admin checks the sender's numeric Telegram ID; missing sender and non-admin users are denied. | Dispatcher-level route tests cover authorized, unauthorized and sender-less messages. This is not a live Telegram message test. |
| Database lifecycle | Async engine, startup Alembic upgrade and finally cleanup for Bot session/engine. | Database and handler tests pass. |
| SQLite reliability | Foreign keys enabled, 5-second busy timeout, FULL synchronous mode and WAL for file-backed databases. | Database tests verify foreign-key activation and migrations. |
| Migration history | Added Alembic initial schema and a second migration for community provenance and verification metadata. | Tests cover repeat upgrade, downgrade/re-upgrade, schema revision and old-record preservation. |
| Community catalog | Stores public title/URL/type, language/category/description and source provenance. URLs normalize to canonical HTTPS t.me links. | Catalog tests cover valid aliases, malformed/private links, duplicate URLs and invalid domain values. |
| Verification lifecycle | New records start as pending; verified/rejected decisions require public evidence. Reopening a decision moves to pending and clears the previous evidence/timestamp. | Transition and evidence-validation tests pass. |
| Catalog query | Stable pagination and filters for community type, verification status, category and language. | Pagination/filter tests pass. |
| CI coverage | Compile and Ruff checks now include migrations/, not only app/ and tests/. | Latest exact-HEAD CI run completed successfully. |

## Privacy and business-rule boundaries

The catalog stores public community metadata only. It does not expose or store third-party member lists, personal profiles, phone numbers, inferred demographics or hidden audience attributes. Private invite hashes and private chat/message paths are not accepted as public catalog URLs. Creating a catalog record does not contact the community or its users.

A catalog record is not a consent record. Public community discovery does not grant permission to message, invite or segment individual Telegram users. Campaign targeting remains opt-in and must be backed by purpose-specific consent.

## CI evidence

Latest verified HEAD: a3f8d9b243ac9c57e31c167425d4f9b45ec12276.

- Run 49148662759: overall success.
- Python 3.12 compile step: success.
- Ruff lint step, including migrations: success.
- Pytest: 94 passed in 2.15s.
- Optional Telegram smoke job: skipped for this commit because it did not carry the [telegram-smoke] marker.

A separate Telegram Bot API smoke test previously passed on implementation SHA e3d73949d6b16e1bd208b67168459415ef5ee04b, run 49146830993. It confirmed the configured token was accepted by getMe and the admin ID setting had valid numeric syntax. It did not exercise a live /admin update or prove continuous polling.

## Remaining acceptance work

- [x] Exact-HEAD compile, lint and pytest verification
- [x] Admin ID allowlist and deny-by-default behavior
- [x] Dispatcher-level authorization routing tests
- [x] Community provenance and verification migration
- [x] Migration regression test preserving an existing community record
- [x] Public catalog service and domain validation
- [ ] Live Telegram /admin test with a real incoming update
- [ ] Admin-facing community catalog commands/UI
- [ ] Campaign lifecycle and transition rules
- [ ] Append-only, purpose-specific consent events and withdrawal enforcement
- [ ] Invite-link lifecycle and attribution within Telegram's documented event limits
- [ ] Aggregate analytics, retention policy, backup/restore and production monitoring

## Audit conclusion

The branch now contains a verified infrastructure base and the first public-community catalog domain service. It is not yet a production-ready audience management system: the operator-facing catalog flow, consent ledger, campaign controls, invite attribution and operational hardening remain outstanding. The next development stage should expose the catalog to administrators without weakening the public-metadata-only boundary, then implement the consent ledger before any campaign delivery functionality.
