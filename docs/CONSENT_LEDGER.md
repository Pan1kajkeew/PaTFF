# V1 Consent Ledger and User-Controlled Consent

**Status:** Implemented as a V1 mechanism; campaign delivery remains disabled.  
**Migration:** \`0003_consent_event_ledger\`  
**User interface:** private-chat \`/consent\` command and inline callbacks.

## Business contract

A Telegram account's presence in a public community is not permission to contact that person. Starting the bot, viewing a consent menu, reading a notice or being present in a campaign audience never grants consent.

Consent is explicit, purpose-specific and independently revocable. The V1 purposes are:

| Purpose key | Meaning |
|---|---|
| \`campaign_updates\` | Campaign-related messages sent by this Telegram Audience Manager operator. It does not authorize unrelated third-party or community messages. |
| \`interest_segmentation\` | Use of interests that the user explicitly supplies for topic segmentation. It does not authorize inferred sensitive attributes or hidden personal profiles. |

A grant for one purpose cannot be reused as a grant for another purpose.

## User flow

1. The user opens a private chat with the bot and sends \`/consent\`.
2. The bot shows the active/not-granted status for each purpose separately.
3. The user selects **Read notice** for one purpose and sees that purpose's text and version.
4. Only a separate **I agree** action appends a grant event.
5. The user can later choose **Withdraw** for an active purpose. This appends a revocation event.
6. Group chats are rejected for menu and callback operations so consent status is not exposed in a shared chat.

The callback's Telegram sender ID is authoritative. The callback payload contains only an action, purpose and notice version; it cannot select a different user's ID.

## Event model

Each \`consent_events\` row records:

- Telegram user ID;
- purpose key;
- event type (\`granted\` or \`revoked\`);
- notice version;
- event source (\`telegram_bot\` for direct bot actions, \`legacy_migration\` for migrated history);
- timestamp.

The current state is determined by the latest appended event for the user/purpose pair. A latest \`granted\` event means active; a latest \`revoked\` event means inactive.

Repeated grant of an already active current notice is idempotent and does not create a duplicate event. Repeated withdrawal of an already inactive purpose does not create another event. Granting again after withdrawal appends a new grant event. Previous events are never updated to represent a later state.

## Persistence and migration guarantees

The database enforces:
- positive Telegram user IDs;
- the supported V1 purpose keys;
- event types limited to \`granted\` and \`revoked\`;
- an index on user, purpose and event ID for current-state lookup;
- SQLite triggers and PostgreSQL triggers that reject UPDATE and DELETE against the ledger.

Migration \`0003_consent_event_ledger\` checks the legacy \`consent_records\` table before creating the new table. If legacy rows contain an invalid user ID or an unsupported purpose, the migration stops and leaves the legacy table unchanged for operator review.

For valid legacy rows, migration emits a \`granted\` event and, where \`revoked_at\` exists, a subsequent \`revoked\` event. This preserves the effective legacy active/inactive state. The original \`consent_records\` rows remain intact as migration evidence.

Downgrade is refused when the ledger contains events. Removing those events would silently destroy consent history. Once the ledger has been used, schema changes must use forward migrations.

## Service contract

The domain service exposes:
- \`get_current_consent_event\`;
- \`has_active_consent\`;
- \`grant_consent\`;
- \`revoke_consent\`.

The service validates the Telegram user ID, allowed purpose and exact current notice version. It flushes within the caller's transaction and does not commit on the caller's behalf.

Every future campaign or segmentation path must check \`has_active_consent\` for the exact purpose immediately before processing the user. A campaign's creation-time audience snapshot is not sufficient. A queued recipient must be rechecked at delivery time; if consent has been revoked, the action must be skipped and no retry may bypass the revocation.

## Production activation gate

The current consent texts are V1 functional notices, not a complete legal/privacy notice. Before campaign delivery is enabled, the product owner must finalize and disclose at least:
- the responsible operator identity and contact route;
- categories of personal data processed and exact purposes;
- recipients/processors and relevant data-sharing arrangements;
- applicable retention and deletion periods;
- how users exercise their rights and withdraw consent;
- the applicable legal basis and territorial requirements.

The bot currently records consent preferences, but no campaign delivery or interest segmentation job is activated by doing so. The presence of an active consent event is necessary for future purpose-specific processing; it is not, by itself, proof that all production compliance requirements have been completed.
