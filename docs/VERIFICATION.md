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

## Feedback release — October 17, 2026

- Research and design are recorded in `docs/FEEDBACK_PLAN.md`; the feature uses Telegram ForceReply, one new D1 table, and no new dependencies.
- **32 unit/deployment/feedback tests passed**, including retry-after-acknowledgement-failure, per-person limits under eight simultaneous database connections, private-chat ownership, expired prompts, Unicode, the existing shopping shortcuts, bounded cleanup/backlog reporting, and owner-reader expiry/pagination.
- The Cloudflare Python Worker build passed. The local workerd/D1 integration passed with only outbound Telegram responses mocked: feedback prompt/reply, direct submission, per-person limits, independent users, duplicate deliveries, shopping separation, and scheduled cleanup.
- Migration `0002_feedback.sql` was applied successfully to the existing production D1 database. It adds `feedback` and its indexes without changing shopping records or the seven-day shopping/receipt retention policy.
- Deployment and authenticated live processing checks succeeded. Telegram `getMyCommands` confirms `/feedback` is registered; Worker health is OK; the expected webhook is registered with zero pending updates and no reported error.
- The private owner reader successfully queried production with a one-record limit. No submission contents were displayed during this verification.
- Feedback expires after 30 days and is normally physically removed by daily cleanup within 31 days. Prompt replies expire after 24 hours; submission limits are 2,000 characters and five per person per rolling 24 hours.

A real person submitting feedback in Telegram has not been exercised by the agent. Command/reply interactions and persistence were verified in local workerd/D1, while live health, authenticated routing, migration, command registration, and owner database access were checked separately.

## Owner notification release — October 17, 2026

- **42 tests passed**, covering owner-only notification routing, plain-text rendering, failed/blocked delivery, bounded retry eligibility, duplicate updates, migration handling of historical submissions, secret configuration, and deployment fallbacks. Existing shopping and feedback behavior also passed.
- The Worker dry-run build passed. Actual local workerd/D1 passed with outbound Telegram mocked, including an immediate owner alert and a simulated 429 followed by successful retry through the five-minute scheduled handler.
- Migration `0003_feedback_notifications.sql` was applied to production without altering shopping records. Notification metadata shares the feedback row's existing expiry. Historical submissions do not generate upgrade alerts.
- The Worker was deployed with the verified owner chat as a secret, immediate notifications, a five-minute bounded retry schedule, and the original daily cleanup. Retention wording was removed from the feedback prompt and acknowledgement.
- Cloudflare initially rejected its bulk-secret endpoint with authentication code 10000; individual secret uploads worked. Deployment now supports that fallback, short Telegram 429 waits, and retries for secret propagation.
- Telegram's resolver temporarily failed to resolve the Worker hostname. Its documented `ip_address` webhook option successfully registered the same HTTPS URL using a freshly resolved public IPv4 address. Deployment resolves a current address only when Telegram reports this DNS failure; no edge address is hard-coded.
- **A live authenticated synthetic feedback submission through the production Worker successfully sent a clearly labelled setup-test notification to the authorized owner's verified private Telegram chat.** D1 confirmed one successful notification attempt. Repeating the same update did not send another notification. The test does not modify any shopping list.
- Final webhook inspection confirmed the expected URL, zero pending updates, and no delivery error. This verifies Telegram accepted the message; reading it on the owner's device was not observed.

The one labelled test feedback row follows normal automatic expiry. A crash after Telegram accepts a message but before success is recorded in D1 can still duplicate an alert with the same reference number. Exhausted attempts remain available in the private owner reader until expiry.

## Multiple-list and sharing release — October 18, 2026

- Feature 001 is implemented and deployed, including migrations `0004_multiple_lists.sql` and `0005_share_replay_quota.sql`. Requirements, decisions and acceptance evidence are in [the feature verification](../specs/001-multiple-shopping-lists/verification.md).
- **66 tests pass**, including existing feedback/shopping regressions, migration, concurrent quotas, atomic rollback, revision/expiry Undo, target-bound invitations, independent active choices, revoked-access reads, and the repeated-sharing quota fix.
- Worker build and actual local workerd/D1 integration passed; external Telegram calls alone were mocked. The 20-item first-use path uses 14 application D1 statements.
- Production cutovers verified maintenance mode, restored private exports locally, checked original item IDs/counts/timestamps, memberships and references, then resumed health/authenticated webhook processing.
- A labelled owner-only live flow created/rendered/deleted a temporary list, verified actual Telegram pin state and operation replay, and restored the owner's prior active list. Test groceries were explicitly bound to the test list/context.
- Two-human client observations and direct production CPU/full-load read/write profiling are unperformed and remain open in the feature checklist. Local multi-person behavior and the owner's real Telegram API path were verified separately.
