# Feedback feature: research and implementation plan

Prepared October 17, 2026.

## Research and decision

Telegram's `ForceReply` opens the normal reply interface, and `setMyCommands` makes `/feedback` discoverable in the command menu. Use these existing Bot API features rather than adding a website, external survey provider, or bot framework. Sources: [ForceReply](https://core.telegram.org/bots/api#forcereply), [setMyCommands](https://core.telegram.org/bots/api#setmycommands).

Offer two paths: `/feedback` followed by a reply to the bot's prompt, or `/feedback Your suggestion`. Avoid a 'next message is feedback' mode: closing the reply interface must leave ordinary grocery messages working normally. Recognize a reply only when Telegram identifies the original sender as this bot and the original text matches the feedback prompt. Require a prompt date within 24 hours; reject expired replies without adding their contents as groceries. Telegram supplies that reply metadata, so no conversation-state table is needed.

Keep feedback in D1, with owner review through the Cloudflare dashboard or a read-only CLI authenticated with existing deployment credentials. The owner has now explicitly requested immediate Telegram notifications to their verified existing private chat. Public bot commands never return feedback records. Collect only message text, chat ID for rate limiting, update ID for deduplication, and submission time; do not collect usernames or shopping-list contents. Tell users that the maintainer can read their submission; omit retention wording from bot messages as requested.

D1 quotas count rows read/written, including index maintenance. Indexed per-person rate checks, one conditional INSERT, unique update IDs, bounded text, and indexed cleanup fit free hosting. No additional package or paid service is needed. Sources: [D1 pricing](https://developers.cloudflare.com/d1/platform/pricing/), [D1 transactions](https://developers.cloudflare.com/d1/worker-api/d1-database/).

## Storage and limits

- New `feedback` table: `id`, `chat_id`, `body`, unique `source_update`, and `created_at`.
- Up to 2,000 Unicode characters per submission; preserve commas and newlines and strip terminal control characters.
- At most five accepted submissions per person in a rolling 24 hours. Enforce in the INSERT itself so parallel submissions cannot bypass a read-then-write check.
- A repeated update returns the original saved result without consuming another submission, including after a Telegram acknowledgement failure.
- Expire feedback after 30 days. The existing daily cron physically deletes expired records, normally by day 31. Delete at most 5,000 expired feedback records per invocation and log a content-free backlog warning if more remain. Existing item and delivery-receipt policies stay unchanged.
- The reader filters expired records even before cron runs, retrieves at most 100 at a time (20 by default), and supports ID-based pagination. Recovery copies and Telegram messages have their own retention.
- At 100 submissions/day, 30 days gives roughly 3,000 rows. Worst-case 2,000-emoji bodies are about 8 KB each, or approximately 24 MB before indexes/overhead. Per-person limits reduce abuse but do not eliminate shared-account quota risk. Monitor growth before expanding public usage.

## Implementation order

1. Add an additive migration with rate-check and expiry indexes; leave existing data intact.
2. Implement the command, stateless reply recognition, validation, atomic rate limit, retry deduplication, and cleanup.
3. Register the command during deployment and add the owner CLI.
4. Test command/reply flows, groceries, expiry, invalid input, retries, limits, and cross-user attacks.
5. Exercise production code and migrations in local workerd/D1 with only Telegram responses mocked.
6. Deploy using existing credentials; verify migration, health, webhook, and command registration. Distinguish these from a real person's Telegram conversation.

## Acceptance

- Both feedback paths save one record and acknowledge receipt.
- Feedback never becomes shopping items; ordinary messages still add groceries.
- A person cannot use someone else's prompt, read other submissions through the bot, or bypass private-chat ownership checks.
- Validation and rate-limit rejection do not partially save data or affect shopping items.
- Old feedback is excluded from owner review and cleaned by cron; no permanent archive is created.

## Completed validation

Implemented and deployed October 17, 2026. All 32 tests passed, the Worker build and local workerd/D1 integration passed, migration `0002_feedback.sql` was applied, and live health, authenticated processing, `/feedback` registration, webhook delivery status, and the owner reader were verified. See [verification results](VERIFICATION.md) for scope and limitations.

## Owner notifications: research and implementation

The simplest free delivery method is `sendMessage` from the existing bot to the owner's existing private chat. Telegram's [Bot FAQ](https://core.telegram.org/bots/faq#my-bot-is-hitting-limits-how-do-i-avoid-this) confirms that normal bot messages are free and describes per-chat rate limits; paid broadcasts are unnecessary. The [sendMessage API](https://core.telegram.org/bots/api#sendmessage) takes a numeric private chat ID. We verified the configured owner's private chat through `getChat` before configuring its numeric ID. Another bot would need creation, another token, and another started conversation. Email would need a sending service and additional credentials. Neither adds value to this request.

Plan and behavior:

1. Remove retention wording from the feedback prompt and acknowledgement, while preserving internal expiry and cleanup.
2. Add notification status, attempts, and next-retry timestamps to the existing feedback table. Mark existing submissions handled to avoid a historical flood, while preserving their content in the reader.
3. Send accepted submissions immediately to the single configured owner ID, as plain text with link previews disabled and no submitting user's identifiers. The recipient is a Worker secret, never derived from an update or username.
4. Atomically claim a two-minute lease before sending. Record success; otherwise retry with bounded exponential backoff, at most eight attempts. A five-minute scheduled task reads at most five eligible rows using a partial index; the daily task retains its existing cleanup responsibility. At idle this adds 288 small scheduled checks/day, within the existing free hosting architecture. Current [Workers pricing](https://developers.cloudflare.com/workers/platform/pricing/) and [D1 pricing](https://developers.cloudflare.com/d1/platform/pricing/) document the account-wide free quotas.
5. Keep failed feedback readable and let existing 30-day cleanup remove its metadata with its body. Delivery is at least once while attempts remain: a crash between Telegram accepting an alert and D1 recording success can duplicate an alert with the same reference number. No unlimited retries or permanent delivery log is introduced.
6. Test immediate routing, blocked/outage responses, retries, duplicate updates, expired/exhausted work, upgrade behavior, user isolation, secret handling, and real local Worker/D1 scheduling; then deploy and perform a clearly labelled live notification test to the authorized owner.

Completed: 42 tests, Worker build, local workerd/D1, production migration/deployment, and a live owner-notification test all passed. Telegram accepted the test alert; D1 recorded one successful attempt and a repeated update was suppressed. Production activation also exercised the supported DNS fallback. Details and delivery limits are recorded in [verification results](VERIFICATION.md).
