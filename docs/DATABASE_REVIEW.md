# Database review

Reviewed October 13, 2026. This is an assessment of the existing implementation and deployed database, not a migration or a change to live retention.

Update, October 18: feature 001 implements named and shared lists. Current authorization uses live list membership and creator authority; an item's original `chat_id` is retained only for source/retry identity. There are now eight application tables. The earlier per-chat findings below are historical. Current schema purposes, lifecycle, migration and verification are documented in [the feature plan](../specs/001-multiple-shopping-lists/plan.md) and [verification](../specs/001-multiple-shopping-lists/verification.md).

Update, October 17: the feedback feature adds a sixth table, `feedback`, for private user submissions with 30-day retention and indexed daily cleanup. Existing shopping-item and receipt retention remains unchanged. See [feedback plan](FEEDBACK_PLAN.md); the observations below describe the earlier five-table schema.

## Verdict

One shared D1 database, two application tables, parameterized SQL, and per-chat ownership checks are appropriate for this shopping bot. A separate database or table per person would add complexity without improving the current private-chat workflow. No users table is necessary while the bot has no user profiles, settings, household memberships, or account-management features.

The implementation does not keep purchased items or delivery records forever. Both expire after seven days, with cleanup once a day. That can mean almost eight days of physical retention if a record crosses the cutoff immediately after a scheduled run. This is longer than a shopping-list Undo feature needs. The application also needs stronger processing coordination before increasing webhook concurrency for a larger audience.

## Evidence from the deployed database

Read-only inspection found:

- Five tables: `items`, `delivered_updates`, `d1_migrations`, `_cf_KV`, and `sqlite_sequence`.
- Two active items, six completed items, and 25 delivery receipts at the time of inspection. No records exceeded the seven-day cutoff.
- Database size: 49,152 bytes. These figures are a snapshot, not an ongoing monitoring guarantee.
- The live cleanup schedule is `17 3 * * *`: daily at 03:17 UTC.
- `EXPLAIN QUERY PLAN` confirms that listing a person's active items uses `items_active (chat_id, completed_at, id)`, rather than scanning everyone's items.
- All 18 existing tests passed. Additional in-memory checks confirmed that another person cannot undo an owner's item, a mismatched sender/chat is rejected, and the owner can undo it.

Only schema and aggregate counts were read from production; shopping item text and user identifiers were not retrieved.

Cloudflare recommends inspecting query plans and indexing common filters to reduce row reads. Its Cron Triggers use UTC. Sources: [D1 indexes](https://developers.cloudflare.com/d1/best-practices/use-indexes/), [Cron Triggers](https://developers.cloudflare.com/workers/configuration/cron-triggers/).

## Why completed items remain temporarily

Tapping an item sets `completed_at` and immediately hides it from the active list. Keeping the row temporarily supports Undo and makes repeated removal requests safe. Its original `source_update` and `source_index` also prevent a repeated add from inserting the same item again while the row exists.

An immediate physical delete would remove the current Undo capability. It would also remove this particular uniqueness guard, so permanent deletion should be paired with durable tracking of applied mutations. Otherwise, an add whose database write succeeded but whose Telegram acknowledgement failed could be inserted again after its original row is deleted.

The current cleanup runs two indexed DELETE statements: old completed rows and old delivery receipts. Active items intentionally have no expiry because people may keep an unfinished list for weeks. There is no purchase-history feature, analytics archive, or message-body log table.

Telegram may retry unsuccessful webhooks and retains incoming updates for up to 24 hours. This supports keeping short-lived deduplication records, but does not establish a need to keep item names for seven days. Source: [Telegram Bot API, getting updates and setWebhook](https://core.telegram.org/bots/api#getting-updates).

## Separation between people

`chat_id` is the ownership boundary for the current private-chat-only product. Before reading or changing a list, the application requires a private chat whose ID matches the sender's ID. The callback sender is checked independently of the item ID inside a button.

- List queries filter by `chat_id`.
- Complete and Undo mutations require both `chat_id` and `id`.
- Parameter bindings prevent item text from being interpreted as SQL.
- A guessed item ID from another person's list cannot retrieve its name, remove it, or restore it.
- Group chats are rejected, so a group ID cannot accidentally become a shared list.
- Delivery receipts are keyed by the bot's update ID. They contain no item names or chat IDs; they track transport messages for one bot. This deployment assigns its own database to that bot. Multiple bots sharing this schema would need a bot ID in the receipt and item uniqueness keys.

This is application-enforced isolation, not a database row-level security policy. Future queries and administrative features must preserve the ownership filter. The Cloudflare account administrator still has database access. Telegram's update IDs support detecting repeats and handling out-of-order delivery; a single 'highest processed ID' is not an adequate replacement for individual receipts. Source: [Telegram Update](https://core.telegram.org/bots/api#update).

## Reliability findings

Item additions are batched and protected by `(chat_id, source_update, source_index)` uniqueness. Complete and Undo set a state rather than blindly toggling it. D1 sessions start at the primary and provide sequential consistency within each request. Cloudflare documents transactional batch execution and session consistency: [D1 database API](https://developers.cloudflare.com/d1/worker-api/d1-database/).

The delivery receipt is written after Telegram responses succeed. There is a crash window between changing the database and saving the receipt. Retrying an add normally preserves the data, but a reply may be sent twice. The initial `delivered()` check is also separate from mutation; concurrent copies of an update can both pass it. A D1 session does not create a transaction around the entire Python handler, and Telegram's HTTP call cannot participate in a database transaction.

The current webhook has one delivery connection. It reduces concurrency for the entire bot, including unrelated people, but it is not a general exactly-once processing guarantee. Before raising concurrency, add atomic update claiming with recoverable leases or per-chat serialization, and separate 'mutation applied' from 'reply delivered'. Preserve retries after interrupted processing; simply marking an update done before processing would lose work.

## Recommended retention and growth policy

These are recommendations, not settings already applied:

1. **Keep active items until their owner buys or deletes them.** Do not silently expire unfinished shopping lists.
2. **Use a much shorter Undo window, such as 24 hours.** Enforce it in the mutation query, so an expired row cannot be restored merely because cron is late. The existing query currently allows this until physical cleanup runs; an in-memory check reproduced it.
3. **Use a short retry safety window, such as 48 hours.** Keep minimal update receipts for that window. As a conservative interim approach, retain completed rows for the same 48 hours and allow Undo only during the first 24. This separates a user-visible Undo deadline from transport retry safety. If item names must be erased immediately after the Undo window, first make mutation tracking independent of those rows.
4. **Run cleanup hourly, in bounded batches as usage grows.** Physical deletion occurs on the next successful run, not precisely at the expiry second. Observe cleanup failures and backlog; a failed cron can otherwise extend retention indefinitely. Do not rely on SQLite/D1 to expire rows automatically.
5. **Add per-person limits before broad public use.** A practical starting point is a few hundred active items per person and a reasonable message-rate limit. Current additions are limited to 20 names per message and 160 characters per name, but there is no total-list or per-person rate cap. These limits should be enforced atomically so concurrent requests cannot bypass them.
6. **Increase webhook delivery connections only after processing coordination is strengthened.** This lets independent users progress without one slow handler delaying everyone.
7. **Keep the existing useful indexes and non-reused IDs.** At much larger list sizes, consider keyset pagination to avoid increasingly expensive offsets. A users/settings table becomes useful only when adding actual user preferences, quotas, or account deletion, rather than merely to establish identity already supplied by Telegram.

The 24/48-hour values are product recommendations with a margin around Telegram's documented update retention, not vendor-mandated guarantees. Cleanup failures, restores, or operator replay still require explicit handling.

D1's Free quotas are shared by everyone in the same Cloudflare account: 5 million rows read/day, 100,000 rows written/day, 5 GB total storage, and 500 MB per database. Index maintenance and cleanup also consume writes. Separate chat IDs prevent data mixing, but do not isolate these shared quotas; one abusive person can affect availability without seeing anyone else's list. Sources: [D1 pricing](https://developers.cloudflare.com/d1/platform/pricing/), [D1 limits](https://developers.cloudflare.com/d1/platform/limits/).

## Deletion boundaries

Removing rows from the live database does not erase existing Telegram chat messages or manually exported SQL backups. D1's automatic Time Travel recovery can retain earlier database versions for seven days on Free, so live deletion is not immediate erasure from every recovery copy. Source: [Time Travel and backups](https://developers.cloudflare.com/d1/reference/time-travel/).

## Purpose of every existing table

| Table | Purpose | Retention |
| --- | --- | --- |
| `items` | Stores each person's shopping items, owner chat ID, creation source, and temporary completion state used by Undo. | Active items persist; completed rows currently expire after seven days and are removed on the next successful daily cleanup. |
| `delivered_updates` | Stores only an update ID and delivery timestamp to avoid reprocessing Telegram retries. It is not a shopping-history table. | Currently expires after seven days, then daily cleanup. |
| `d1_migrations` | Wrangler's record of which SQL schema upgrades have been applied, preventing them from running twice. | Keep; entries are schema history, not user activity. |
| `sqlite_sequence` | SQLite's small AUTOINCREMENT counter table. It prevents committed item IDs being reused after deletion, so old buttons cannot accidentally target a new item with a recycled ID. | Keep; counters are not item-history records. |
| `_cf_KV` | Cloudflare-managed internal key-value housekeeping table. The shopping bot does not read or write it. | Leave under Cloudflare's management. |

Sources for framework tables and ID allocation: [D1 migrations](https://developers.cloudflare.com/d1/reference/migrations/), [SQLite AUTOINCREMENT](https://www.sqlite.org/autoinc.html), [D1 SQL/schema inspection](https://developers.cloudflare.com/d1/sql-api/sql-statements/).
