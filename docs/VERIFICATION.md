# Verification

Checked October 12, 2026.

- **18 unit and deployment tests passed** with `uv run python -m unittest discover -s tests -v`, including dotenv aliases, environment precedence, deployment ordering, secret redaction, email-verification errors, authenticated activation checks, and configuration handling on fresh clones.
- **Cloudflare Worker dry-run build passed** with Wrangler 4.149.0, workers-py 1.17.7, and workers-runtime-sdk 1.9.3. The runtime compatibility date is 2026-10-12.
- **Actual workerd + local D1 integration passed** with `python tests/integration/run.py`: health, webhook secret enforcement, request validation, add/list/remove/undo, list isolation, duplicate delivery receipts, and scheduled cleanup.
- The integration fixture intercepts only outbound Telegram HTTP calls. The production Telegram adapter still serializes requests and parses fixture responses, and production SQL runs through the actual D1 binding.
- The deployment script reads the owner's `telegram_token` from `.env` and has successfully validated `@list_kharid_bot` through Telegram's live `getMe` endpoint. Cloudflare OAuth login is available and remote D1 migrations have been applied.
- **Production deployment succeeded** after Cloudflare account email verification. Bot: [@list_kharid_bot](https://t.me/list_kharid_bot).
- The deployed Worker returns **200** with `{"ok": true}` from `/healthz`. An authenticated no-op update successfully exercised the live webhook, Python runtime, and D1 delivery receipt writes before activation. Unauthenticated webhook requests return **403**.
- Telegram's live `getWebhookInfo` confirms the expected HTTPS webhook, **zero pending updates**, and **no delivery error**. The bot command menu and description were configured successfully.
- Health checks use an explicit deployment-client User-Agent: Cloudflare rejected urllib's default client signature with error 1010.

Not verified: a real user's Telegram conversation or sustained-load CPU behavior. The live Free-plan runtime passed the authenticated smoke check. Open the bot, press Start, send items, then use `/list` and the item buttons.
