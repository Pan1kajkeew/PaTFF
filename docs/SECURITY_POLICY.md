# Security policy — initial

- Never commit bot tokens, API hashes, API IDs where restricted, login codes, passwords, session files or database contents.
- Load secrets from environment variables or a dedicated secret manager.
- Encrypt any future MTProto session material at rest; restrict filesystem permissions.
- Never write credentials, authorization codes or session strings to logs.
- Restrict administrative commands to configured numeric Telegram user IDs.
- Validate and minimize stored personal data.
- Record consent purpose, timestamp, notice version and withdrawal.
- Support deletion/retention workflows for consent-based user data.
- Keep audit logs for privileged operations without logging secrets.
- Backups must be access-controlled and encrypted before production use.
