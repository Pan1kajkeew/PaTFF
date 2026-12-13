# Local setup and secret handling

## 1. Create a Telegram bot

1. Open Telegram and start a chat with `@BotFather`.
2. Run `/newbot` and follow the prompts.
3. Copy the bot token once. Treat it as a password.

## 2. Obtain the administrator Telegram ID

The application authorizes administrators by numeric Telegram user ID, not by phone number.

Use a reputable ID lookup bot such as `@userinfobot` to view your own numeric Telegram ID. Verify the returned account is yours before adding it to configuration.

## 3. Configure the local environment

From the repository root:

```bash
cp .env.example .env
```

Edit `.env`:

```dotenv
BOT_TOKEN=PASTE_BOTFATHER_TOKEN_HERE
ADMIN_IDS=123456789
DATABASE_URL=sqlite+aiosqlite:///./data/audience_manager.db
LOG_LEVEL=INFO
```

Replace the example ID with the numeric ID you verified. Multiple administrators can be separated by commas.

## 4. Install and run

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
python -m app.main
```

On Windows, activate the virtual environment with `.venv\Scripts\activate`.

Application startup applies pending Alembic migrations before starting Telegram polling. Do not edit the database schema manually; add a new migration for every schema change.\n\n## 5. Public repository safety

This repository is public. Never commit or paste into source files:
- `.env` or bot tokens;
- Telegram login codes, passwords, API hashes or session files;
- database files, backups or user exports;
- invite links intended to be private.

The repository's `.gitignore` excludes `.env`, session files and local database files. `.env.example` contains placeholders only and is safe to commit.

If a token is ever committed or exposed, revoke it immediately through BotFather and generate a replacement. Removing it in a later commit does not make the old token safe.

For deployment through GitHub Actions, store secrets in the repository's Settings → Secrets and variables → Actions. Do not put secret values in workflow YAML.