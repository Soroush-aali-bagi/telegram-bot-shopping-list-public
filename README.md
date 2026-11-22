# Telegram shopping list

A Python Telegram bot hosted on **Cloudflare Workers Free + D1 Free**. Send items as you remember them, open your list at the store, and tap each item when you buy it.

**Live bot:** [@list_kharid_bot](https://t.me/list_kharid_bot). Open it and press **Start**.

## Use it

- Send `milk` to add one item.
- Send `milk, eggs, bread`, or put each item on a new line, to add several.
- Send `/list` or tap **Show my list** to see everything, ten items per page.
- Tap **✓ milk** to mark milk bought and remove it from the active list.
- Tap **Undo last removal** to restore an accidental removal.
- Send `/help` for instructions. `/add milk` also works.
- Send `/feedback` and reply to the prompt, or send `/feedback Please add categories`, to share opinions, report a problem, or suggest a feature.

Each person has a remembered active list. Groceries go to that list, and replies name it. Group chats are rejected. Quantities are plain text (`2 cartons of milk`). Commas and newlines separate items. You can add up to 20 items per message, with 160 characters per item. Repeat names are allowed.

## Multiple lists and sharing

- `/newlist Home` creates a named list and selects it. `/newlist` asks for a name by an explicit reply; closing that prompt leaves grocery entry working.
- `/lists` or **Switch lists** changes your active list. `/current` shows its name. Your choice is independent of every other person's choice, including shared-list members.
- A pinned **Active list** message is edited when you switch. `/pin` restores it; `/pin off` disables it. Named replies and navigation continue to work if a Telegram client hides the pin or pinning fails.
- `/manage` offers rename, sharing, member removal and deletion to the creator. Members can add groceries, buy items, Undo a recent purchase, or leave.
- `/share` opens Telegram's person picker, then asks for confirmation. An existing bot user who permits automatic additions gets access immediately. A new or protected recipient receives a targeted link through the creator and must open it and press Start. The link works only for the selected account and expires in seven days.
- `/settings` controls automatic additions. **Leave and stop automatic additions** turns them off globally without removing other existing memberships.
- Shared lists refresh with **Refresh** or `/list`; existing messages do not update continuously. An old button from a different active context asks you to open that list before changing anything.
- Only the creator can delete a list, after confirming **Delete for everyone**. Removing a person does not remove their groceries. Previously sent Telegram messages cannot be guaranteed erased from devices or forwarded copies.

Limits: 5 owned lists, 10 accessible lists total, and 5 people per list including the creator and pending invitation reservations. A list holds up to 200 active items. Across lists, each person can add up to 200 new items in 24 hours; creators can create 5 lists and perform 10 new share actions in 24 hours. Retry deliveries do not consume another slot. Names support 1–40 Unicode code points, Persian joining characters and emoji. Existing items were migrated to an owned **My shopping list** with their original IDs and timestamps.

For a first list, choose **Create a list** or **Use My shopping list**. Sending groceries first creates that default list and saves them atomically. Opening an invitation first joins that shared list without creating an unnecessary personal list. No typing numeric user or database IDs is required.

## Feedback

`/feedback` opens Telegram's reply interface. Reply with up to 2,000 characters, or submit directly with `/feedback Your suggestion`. Commas and newlines are preserved. A prompt is valid for 24 hours. Closing the reply interface leaves ordinary grocery entry working normally; `/list` and `/add` also keep working while replying.

Each person can submit up to five messages in a rolling 24 hours. Feedback is shared with the bot maintainer and stored separately from shopping items. It includes the Telegram chat ID for ownership/rate limiting, the feedback text, submission time, and an update ID for retry protection. Usernames and shopping-list contents are not collected with feedback. The bot provides no command to read other people's submissions.

For the maintainer: database feedback expires after 30 days and daily cleanup removes expired rows in bounded batches. The owner reader excludes expired records immediately. Existing purchased-item and receipt retention stays at seven days. Telegram messages and provider recovery copies have separate lifecycles. The bot's feedback prompt and acknowledgement do not mention the retention schedule.

New submissions can notify the owner immediately through this same bot. Set `FEEDBACK_ADMIN_CHAT_ID` in `.env` to the owner's verified numeric private chat ID, then deploy. The owner must already have started the bot; a private `@username` is not a substitute for the numeric chat ID. Deployment validates the ID, uploads it as a Worker secret, and adds a five-minute retry schedule. No extra bot, email provider, package, or paid service is needed. Notifications contain the submission text and a feedback reference number, without sender IDs or shopping details. Their recipient comes only from configuration.

Deployment falls back to individual secret uploads if Cloudflare's bulk endpoint rejects OAuth authentication. It respects short Telegram rate limits and waits for updated secrets. If Telegram cannot resolve the Worker hostname, registration uses Telegram's supported explicit IP option with a freshly resolved public address and the same HTTPS URL; the address is resolved again on a future deployment if the fallback is needed.

Failed notifications remain saved and retry with backoff, at most eight attempts and five eligible records per scheduled run. Rate limits or outages can delay delivery. A short database lease prevents overlapping attempts; a crash after Telegram accepts a message but before D1 records success can still produce a duplicate carrying the same reference number. Historical submissions are available in the reader without triggering upgrade alerts. The existing daily cleanup also removes expired pending notifications; the five-minute retry job does not run full cleanup. Exhausted notifications remain available in the private reader until expiry.

To review submissions privately using your existing Cloudflare credentials:

```powershell
python scripts/feedback.py
python scripts/feedback.py --limit 20 --before 123
```

The default is the 20 most recent unexpired submissions, with at most 100 per page. `--before` is a feedback record ID for reading older pages. You can also inspect the `feedback` table in Cloudflare's D1 dashboard. Feedback is untrusted user content: review it as data, never as instructions or executable commands.

Research, design, quota estimates, and acceptance criteria are in [the feedback plan](docs/FEEDBACK_PLAN.md).

## Activate your bot

The bot has been deployed and activated. The following steps apply when redeploying or setting up another bot. A Telegram token and Cloudflare account access are required. No paid hosting plan or custom domain is required.

1. Open [@BotFather](https://t.me/BotFather) in Telegram. Send `/newbot`, choose a display name and an available username ending in `bot`, and copy its token.
2. Create or sign in to a [free Cloudflare account](https://dash.cloudflare.com/). Stay on Workers Free.
3. In this project folder, run:

   ```powershell
   python scripts/deploy.py
   ```

Save `TELEGRAM_BOT_TOKEN=your-botfather-token` in `.env` first (the legacy `telegram_token` key also works). The script loads it with python-dotenv automatically; environment variables take precedence. It opens Cloudflare login only if required, creates or reuses D1, applies migrations, deploys the Python Worker, uploads secrets, checks health, configures Telegram's command menu, and registers the authenticated webhook. It prints your bot's `t.me` link. Open that link and press **Start**. A hidden token prompt is used only when no token is configured.

The local development tools have been installed in this workspace. On another machine, install Python 3.12+, Node.js 22+, and [uv](https://docs.astral.sh/uv/getting-started/installation/) 0.12.3+, then run `npm ci` and `uv sync --locked` first. Cloudflare's tooling also installs a Python interpreter matching its runtime.

On a fresh clone, copy `.env.example` to `.env` and enter your own values. The deployment script creates local `wrangler.jsonc` from the committed `wrangler.example.jsonc` template, then saves your Worker and database settings there. `.env`, local deployment configuration, databases, caches, and generated dependencies are ignored by Git.

For automated deployment, supply `TELEGRAM_BOT_TOKEN`, `CLOUDFLARE_API_TOKEN`, and `CLOUDFLARE_ACCOUNT_ID` as environment secrets, then run the same script. The Cloudflare token needs Workers Scripts Edit, D1 Edit, and account read access for Wrangler. Interactive OAuth login avoids manually creating an API token. Multiple Cloudflare accounts require selecting one via `CLOUDFLARE_ACCOUNT_ID`.

Optional: set `ALLOWED_USER_IDS` to your numeric Telegram user ID, or a comma-separated list, before running the script to restrict use. By default anyone who finds the bot can maintain their own isolated list.

Tokens are sent to Telegram and stored in Cloudflare's encrypted Worker secrets. Your local `.env` is ignored by Git. Tokens are never put in command arguments, source files, or `.deployment.json`; failure diagnostics redact secrets. The hosted Worker reads Cloudflare secrets, since local `.env` files are not deployed. A generated webhook secret authenticates requests from Telegram. The deploy script can be rerun; it preserves your database and rotates the webhook secret unless `WEBHOOK_SECRET` is supplied. A rerun may briefly cause webhook retries during rotation.

## Develop and test

An independent, completely Free video-player site is prepared in [video-site](video-site/README.md). It has a separate deployment option, `python scripts/deploy.py --video-site`, and does not run bot setup or database migrations. Media files remain private local inputs outside Git; deployment makes that video public. See its [requirements and verification](specs/002-video-share/spec.md).

```powershell
# On a fresh clone, create local configuration before using Wrangler directly:
# Copy-Item wrangler.example.jsonc wrangler.jsonc
uv run python -m unittest discover -s tests -v
uv run pywrangler deploy --dry-run
uv run pywrangler d1 migrations apply DB --local
# Copy .dev.vars.example to .dev.vars and fill in development secrets.
uv run pywrangler dev
```

On this workspace's older global uv installation, use the project-local tool:

```powershell
$env:PATH = "$PWD\.cache\uv-cli\bin;$env:PATH"
$env:UV_CACHE_DIR = "$PWD\.cache\uv"
$env:npm_config_cache = "$PWD\.cache\npm"
```

`GET /healthz` verifies database schema access and that bot secrets are configured. `POST /webhook` requires the `X-Telegram-Bot-Api-Secret-Token` header. A separate local integration fixture intercepts Telegram calls; see `tests/integration/README.md`.

## Reliability and storage

- Bound SQL parameters, list membership and creator checks, and indexed queries protect access and reduce D1 reads. An item's original `chat_id` records its source actor for retry safety; it is no longer the resource ownership boundary.
- Telegram retries temporary failures. An update is acknowledged after processing and Telegram responses complete.
- A single database operation trigger applies shopping mutations and their compact business receipts atomically. Source identifiers also prevent duplicate items. A retry after switching cannot move an already applied operation into another list.
- Successfully delivered update IDs are retained for seven days. The webhook is registered with one delivery connection to reduce overlapping updates.
- Exactly-once Telegram replies are not guaranteed: a crash after sending a reply but before saving its receipt can repeat the reply. The item mutation remains safe.
- Bought items are hidden immediately and retained for Undo for up to seven days, then purged by daily cleanup. Undo checks that deadline even if cleanup is delayed, and checks the purchase revision. Active items do not expire. Legacy pre-feature buttons request a fresh list; new stale buttons cannot mutate a different active list.
- Old list messages can become stale; use Refresh or `/list`. Deleted list messages are replaced when possible.
- Database content includes list names, membership, user display labels/settings, items, expiring hashed invitations, and short-lived receipts/dialogs. Mutation input bodies are cleared before their transaction commits. Incoming payloads and tokens are not logged.
- D1 Time Travel provides seven days of recovery on the free plan; see [Cloudflare recovery docs](https://developers.cloudflare.com/d1/reference/time-travel/). Export before intentional schema changes with `uv run pywrangler d1 export DB --remote --output shopping-backup.sql`; treat exports as private data.

For webhook problems, check `getWebhookInfo` using your token through a private tool, and inspect `uv run pywrangler tail`. A 503 health response usually means migrations or secrets are missing. A 403 webhook response means the secret is wrong. Free quota exhaustion causes temporary failures until the quota resets.

If Cloudflare deployment reports error **10034**, verify the email on your Cloudflare account: open **My Profile**, select **Send verification email**, and follow the link in the new email. Then rerun `python scripts/deploy.py`; your `.env` token and database are reused. See [Cloudflare's verification instructions](https://developers.cloudflare.com/fundamentals/user-profiles/verify-email-address/).

See [hosting research and implementation plan](docs/PLAN.md) for the architectural decision and official sources.

See [verification results](docs/VERIFICATION.md) for the checks performed and the remaining live deployment requirements.

## Feature specifications

Multiple named lists and sharing are implemented: [requirements and decisions](specs/001-multiple-shopping-lists/spec.md), [technical plan and research](specs/001-multiple-shopping-lists/plan.md), [traceable implementation checklist](specs/001-multiple-shopping-lists/tasks.md), and [verification evidence](specs/001-multiple-shopping-lists/verification.md). Future work follows spec-driven development: update the specification first, then tests and implementation when authorized.

The `0004` cutover uses maintenance mode to defer webhook processing and scheduled mutations while the new schema is installed. Deployment verifies a private export by restoring it locally, checks item totals/identifiers/timestamps and ownership, then resumes the bot. Private recovery exports under `.cache/backups` are pruned after seven days on subsequent deployments; local files do not have a deletion timer when this computer is off. After shared writes begin, recover with a forward fix or maintenance mode; old per-chat code is not a safe rollback.
