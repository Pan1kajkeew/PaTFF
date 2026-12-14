# Telegram smoke-test scope

The optional GitHub Actions smoke job is read-only. It:

- validates that the repository's `BOT_TOKEN` and `ADMIN_IDS` Actions secrets are present;
- validates that administrator IDs are positive numeric values;
- calls Telegram Bot API `getMe` to confirm that the token is accepted;
- closes the Bot API HTTP session.

It does **not** send messages, create or revoke invite links, inspect users, join chats, run polling, validate incoming update routing, or prove sustained production operation.

A successful run therefore confirms token/API connectivity and administrator-ID configuration only. A separate controlled acceptance test is still required for actual `/admin`, `/invite_*`, consent callbacks, incoming updates and long-running polling. That test must use an operator-administered test chat and must not contact non-consenting users.
