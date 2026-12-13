# V1 Initial Engineering Audit

**Repository:** `Pan1kajkeew/PaTFF`  
**Branch:** `feature/v1-core-infrastructure`  
**Audit baseline:** `d7065e2e9dcd378f8a98e6e44e3f85f66432ed2d`  
**Follow-up fix:** `7458d8cb7df318060be9c5194b537f1c969a135b`  
**Status:** Initial source review completed; runtime and Telegram-secret smoke verification remain pending.

## Scope reviewed

- Application entry point and router registration
- Pydantic settings and admin ID parsing
- Async SQLAlchemy engine/bootstrap
- ORM models
- Admin and start handlers
- Existing unit tests
- GitHub Actions CI and Telegram smoke workflow
- Dependency metadata and secret exclusions

## Confirmed findings

| Area | Finding | Impact | Required action |
|---|---|---|---|
| Async SQLAlchemy dependency | CI test collection failed because `greenlet` was not installed. | Database tests could not import SQLAlchemy asyncio. | Changed dependency to `sqlalchemy[asyncio]>=2.0,<3` in commit `7458d8c`. CI rerun required. |
| Database lifecycle | Startup uses `Base.metadata.create_all()`. | No versioned schema history or controlled upgrade/downgrade path. | Introduce Alembic before treating schema changes as production migrations. |
| Settings validation | `parse_admin_ids` converts values with `int()`, but malformed values are only rejected when the property is accessed. | Configuration errors may surface later during request handling. | Move parsing/validation into settings construction and add invalid-input tests. |
| Command coverage | Only `/start` and `/admin` handlers exist. | `/help`, `/health`, and unknown-command UX are not implemented. | Add explicit handlers and dispatcher tests. |
| Models | Initial entities exist, but status values and several domain invariants are free-form or not constrained. | Invalid state transitions and inconsistent records are possible. | Add domain constraints, indexes and service-layer validation with migrations. |
| Consent history | A unique constraint exists for user and purpose, while consent and revocation timestamps are stored on one row. | Re-consent history can overwrite or complicate historical evidence if implemented naively. | Define append-only consent event/history semantics before implementing workflows. |
| Community metadata | Current model has a basic URL/title/type/source and created timestamp. | Verification state, update timestamp and source evidence are not represented. | Extend catalog schema with validation and provenance. |
| Telegram integration | Smoke workflow calls `getMe`, but has not yet been run against the newly configured repository secrets. | Actual token validity and secret availability are unconfirmed. | Run manual workflow after it is available from the default branch. |

## CI evidence

At baseline commit `d7065e2e9dcd378f8a98e6e44e3f85f66432ed2d`, run `49145355375` failed during pytest collection:

- compileall: passed;
- Ruff: passed;
- pytest: failed before executing tests;
- root cause: missing `greenlet` required by SQLAlchemy asyncio.

The dependency correction was committed as `7458d8cb7df318060be9c5194b537f1c969a135b`. The follow-up CI run must be checked before declaring this issue closed.

## Security and privacy review

- `.gitignore` excludes `.env`, local database files and Telegram session files.
- Workflow YAML references GitHub Secrets rather than embedding credentials.
- No member-list scraping or unsolicited messaging is part of the current implementation.
- The exposed historical bot token must remain revoked; only a newly rotated token may be used.
- Repository secret values are not readable through the GitHub API and must not be copied into source files or logs.

## Current acceptance status

- [x] Initial repository and source review
- [x] Confirmed root cause of initial CI test-collection failure
- [x] Committed SQLAlchemy asyncio dependency correction
- [ ] Follow-up CI run passes on exact HEAD
- [ ] Admin configuration validation hardened and tested
- [ ] Alembic migrations implemented and tested
- [ ] Telegram secret smoke test successfully executed
- [ ] Command and dispatcher behavior tested
- [ ] Community, campaign and consent services implemented

## Audit conclusion

The repository is an early V1 foundation, not a production-ready audience management system. The highest-priority work is to establish deterministic configuration validation, reliable schema migrations, verified Telegram connectivity, and tested command authorization before expanding business functionality.
