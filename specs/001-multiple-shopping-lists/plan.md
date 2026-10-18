# Technical plan: multiple shopping lists

Feature 001 · Version 1.1 · Updated October 18, 2026 · Implemented and deployed; see verification evidence.

Requirements are authoritative in [spec.md](spec.md). Execution order and evidence belong in [tasks.md](tasks.md).

## 1. Research and feasibility

Official documentation checked October 17 and rechecked October 18, 2026:

| Finding | Design implication | Source |
| --- | --- | --- |
| Private-chat messages can be pinned; private pin notifications are silent. | One editable status message is feasible; client visibility remains outside the bot's control. | [pinChatMessage](https://core.telegram.org/bots/api#pinchatmessage) |
| Private person-selection buttons return user IDs; selecting someone does not guarantee bot access to that person. | Prefer the person picker; preserve a new-user invitation path. | [KeyboardButtonRequestUsers](https://core.telegram.org/bots/api#keyboardbuttonrequestusers), [SharedUser](https://core.telegram.org/bots/api#shareduser) |
| A normal bot cannot initiate a private conversation with an unknown person. | A new partner must start the bot once; zero interaction is possible only for an already reachable user. | [Bot introduction](https://core.telegram.org/bots#how-are-bots-different-from-users) |
| Bot startup links carry short parameters. | Recipient-bound opaque invitation tokens fit the existing bot. | [Deep linking](https://core.telegram.org/bots/features#deep-linking) |
| D1 batches are transactional; sessions alone are not transactions. | Commit permission/cap checks, mutation and receipt in a single atomic operation/batch. | [D1 database API](https://developers.cloudflare.com/d1/worker-api/d1-database/) |

Free-plan constraints checked in [D1 pricing](https://developers.cloudflare.com/d1/platform/pricing/), [D1 limits](https://developers.cloudflare.com/d1/platform/limits/), and [Workers limits](https://developers.cloudflare.com/workers/platform/limits/): D1 has 5 million rows read/day, 100,000 written/day, 5 GB/account but only 500 MB per Free database, and 50 queries per invocation. Worker Free CPU remains a strict constraint. Account-wide allowances are not this feature's private budget. Recheck during implementation because provider limits can change.

No new hosting, email provider, bot token, queue service or paid plan is needed. A real two-account/client test is still required to verify pin visibility and person-selector UX; research confirms API support, not the exact experience on every Telegram client.

## 2. Architecture and invariants

Keep the existing Python Worker, D1 adapter, authenticated webhook, one Telegram delivery connection, and free account. Split domain operations in `src/bot.py` into focused store methods/modules if needed; avoid adopting a heavy bot framework.

The current item `chat_id` simultaneously identifies recipient and ownership. The new model separates:

- Actor/private conversation: verified Telegram user ID.
- Resource: stable, globally non-reusable list ID.
- Access: current `(list_id, user_id)` membership; creator is the owner recorded on the list.
- Routing: one active list and context version per actor.
- Delivery destination: the actor's private chat; sharing never redirects ordinary responses to another member.

Name normalization is NFC, trimmed/collapsed whitespace, and case-folding for the owner-local comparison key. Count the 40-character limit as Unicode code points after normalization, with at least one visible character; preserve meaningful ZWNJ/ZWJ but strip other controls. Do not add a dependency just to count grapheme clusters.

Every resource query joins/checks live membership and nondeleted list state. Manager operations additionally require `owner_user_id = actor`. Access checks and mutations share the same transaction boundary; no API-layer precheck is the sole guard. Keep `ALLOWED_USER_IDS` restrictions: a recipient outside a configured allowlist cannot join until allowed; do not silently enlarge the allowlist.

## 3. Proposed schema and table purposes

Finalize actual DDL only during implementation. These are logical fields and constraints, not an executable migration.

| Table | Purpose and key fields | Lifecycle |
| --- | --- | --- |
| `bot_users` (new) | One per known person: numeric `user_id` PK, bounded display label, nullable `active_list_id`, increasing `context_version`, `allow_auto_share`, `pin_enabled`, `status_message_id`, `status_dirty`, creation time; one compact pending dialog with kind/list/prompt/request ID and expiry. No phone number or username directory. | Durable settings while used; overwrite dialog fields, clear at 15-minute expiry. Delete dialog payload, not the whole user. Blocking is not deletion. |
| `shopping_lists` (new) | Non-reusable ID; `owner_user_id`; `name`, normalized owner-local `name_key`; creation and nullable deletion time; list revision. Unique live `(owner_user_id, name_key)`. Creation identity linked to the operation receipt. | Live until creator deletion. Deleted row is a tombstone while bounded child erasure and the seven-day replay window complete; clear its human-readable name on deletion. |
| `list_members` (new) | Composite PK `(list_id, user_id)`, joined time. One row per current participant including creator; the list owner field is the single authority, avoiding a conflicting role flag. | Delete on leaving/removal/list deletion; no permanent former-member log. |
| `list_invites` (new) | Token hash PK, list/creator/recipient numeric IDs, creation/expiry time. Unique pending `(list_id, recipient_user_id)`; target-bound, expiring seat reservation. Never store the plaintext token or message transcript. | At most 7 days; remove on consumption/revocation/reissue, with business receipt handling retries. Expired reservations are ignored immediately and deleted daily. |
| `mutation_receipts` (new) | Unique bot `update_id`, actor ID, operation kind, frozen target list/context, compact result/resource IDs and accepted item count, creation time; attempt nonce used inside an atomic batch if needed. No item bodies, invitation tokens, or permanent event history. | Seven days. Supports mutation idempotence, route freezing and indexed rolling rate limits even after list deletion. |
| `items` (changed) | Existing non-reusable ID and name; required `list_id`; retain original source actor (`chat_id`, then optionally rename in a later migration), `source_update/source_index`, creation/completion time; add item revision. Original actor is for deduplication, not access. | Active items persist. Completed items expire after seven days. Deleted-list items become inaccessible immediately and are purged in bounded chunks. |
| `delivered_updates` (existing) | Transport acknowledgement receipt, separate from the atomically committed business result. | Existing seven-day retention. |
| `feedback` (existing) | Private maintainer feedback and its notification metadata. It is not part of any shopping list or member sharing. | Existing 30-day expiry and bounded cleanup; preserve current feedback notification behavior. |

Platform tables (`d1_migrations`, `sqlite_sequence`, `_cf_KV`) remain platform metadata, not new product logs.

Required indexes: membership `(user_id, list_id)` and PK reverse order; live lists by owner and creation; live owner/name uniqueness; active items `(list_id, completed_at, id)`; completed-item expiry; invites by `(list_id, expires_at)` and expiry; receipts `(actor_id, operation_kind, created_at)` plus expiry; deleted-list cleanup; dialog expiry if globally cleaned. Preserve global source-actor/update/index uniqueness for item replay protection. Inspect query plans in the actual local D1 runtime.

Enforce foreign keys/checks where supported, but avoid an unbounded item cascade during a deletion request. Active-list pointers are nullable and must be validated against membership. Any tombstone purge first clears remaining references. Numeric IDs must safely hold Telegram's documented large IDs.

## 4. Atomic operations and replay safety

The most important regression is a retried grocery addition after its sender switched lists. Resolve/freeze routing and commit a business receipt with the mutation. Reading `active_list_id` afresh on a retry and relying only on today's item uniqueness is insufficient.

Use a single conditional SQL mutation or D1 transactional batch. A viable batch design inserts an operation receipt with a per-attempt nonce, chooses the target through SQL from current state, gates every subsequent write on that new receipt/nonce and valid permissions/caps, then records its final outcome in the same batch. Existing receipt means return its previous outcome, never apply again. Do not insert a committed “delivered” marker before doing work. Do not use unsupported multi-request `BEGIN`/`COMMIT` around D1 calls.

The implementation must demonstrate all-or-nothing behavior for a 20-item addition, including a cap rejection. Record rejected outcomes where required to prevent a retry from becoming a different operation later. No committed half-created list, creator membership, invitation seat, or business receipt may escape the batch.

For a mutation whose receipt already exists, recheck current access before showing any resource details; removal must not expose old result names. A committed result remains committed even if its acknowledgement is lost. Duplicate Telegram replies remain possible; exactly-once outbound messages are not claimed.

Switches increment `bot_users.context_version`. Mutating callbacks carry a compact versioned action, list/item IDs and context version, staying within Telegram's callback-data size. Validate syntax, sender, membership, nondeleted resource, expected context and item state in the mutation. Undo uses the completion revision, so an old undo cannot revive a newly repurchased item. Completion timestamps change only on the first active-to-completed transition.

Simultaneous revoke/buy/Undo operations use transaction order: an already committed buy may stand, but no later unauthorized operation succeeds. Keep webhook connections at one; this setting does not replace database correctness, because retries and scheduled work can overlap.

## 5. Conversations, sharing and status

- Persist one 15-minute explicit-reply management dialog per person. Feedback recognition retains precedence. The person picker delivers a service message without ordinary text; dispatch `users_shared` before generic “send text” handling. Check stored request ID, owner, list and prompt age. No pending-dialog mode captures arbitrary future groceries.
- Sharing first checks creator confirmation and membership/cap rules atomically. Known bot users with automatic sharing enabled get membership immediately. A send failure does not revoke that membership. If Telegram refuses delivery, tell the creator that access was granted and the recipient can open the bot and use `/lists`; do not pretend a notification was delivered. Reachability is not guaranteed, even for known users.
- For unknown/protected recipients, generate at least 128 bits of cryptographic randomness, base64url encode and hash the token. Bind the invitation to the selected numeric recipient ID. Use a short `start` payload and never log it. Recheck creator/list status and recipient policies/caps on redemption. Wrong-account requests receive no list details. Deleting or revoking membership invalidates relevant outstanding invitations.
- An unexpired invite reserves one list seat. Redemption atomically replaces that reservation with membership, avoiding double-counting. Direct additions account for all unexpired reserved seats. Recipient totals are checked when membership is granted; do not create unlimited placeholder user rows from share selections.
- Store the token hash only. After a crash between creating an invitation and delivering its plaintext link, require an explicit “Regenerate invitation” action that revokes/replaces it without double-consuming a share quota; do not pretend the original plaintext can be recovered from its hash. A retried webhook may return the existing invitation state with this action.
- The bot keeps one status pointer per person. Make the database choice authoritative before external edits. If status editing/pinning fails, set `status_dirty`; retry repair on that person's next interaction with no new background polling. A delayed UI edit must check the current context version so it cannot overwrite a newer selection. Never unpin someone else's message.
- New membership, removal and deletion notifications are best-effort, bounded to the affected people (maximum five). No new permanent delivery log/outbox and no item-change fanout. Retry loops in the request are bounded; failed notifications do not grant access incorrectly or roll back valid mutations. Existing feedback retries remain unchanged. Access is always rechecked, even when a stale pin could not be repaired.

## 6. Deletion, cleanup and capacity

Immediately mark a creator-deleted list unavailable, remove/revoke access and invitations, repair affected active pointers/context versions, and mark status repair needed. Do not synchronously cascade through unbounded completed history. Erase child items in indexed chunks of at most 500 per cleanup operation. Retain a minimal nameless tombstone for at least the seven-day replay window and until its children/references are gone, then purge it. IDs are never reused.

Daily cleanup keeps existing seven-day purchased-item/transport receipt and 30-day feedback policies, adding expired invites/dialog fields/business receipts and deleted-list chunks. Add bounded work, a maximum statement/row budget per run, and content-free backlog diagnostics. The five-minute feedback retry invocation must not run this expanded cleanup. Large migrations/backlogs require resumable work, not increasing an unbounded invocation.

At the configured limits, a person can access at most 2,000 active items, but list views still fetch only 10 items/page. This is a storage ceiling, not a target request size. Each list has at most five memberships; each person at most ten. A live shared item exists once, regardless of the number of members.

Target normal shopping paths below 35 D1 statements even for a 20-item add, with fewer for single-item actions; count actual statements and index writes, not only HTTP subrequests. Stay below D1's 50-query invocation limit, bound parameters per statement, and measure Worker CPU locally and in a narrow later live check. Provider quota exhaustion produces a recoverable error; never acknowledge an unapplied mutation as successful or automatically upgrade plans.

## 7. Existing-data migration and release strategy

Implementation was authorized October 18. Release procedure:

1. Inventory exact current schema/migration numbers and aggregate sizes. The current repository has migrations through `0003`; choose the next unused number at implementation time. Use private recovery/export procedures and verify restore steps.
2. Prepare an expand/backfill/cutover migration. Backfill one owned list and creator membership for each distinct legacy item owner, assign all their items to it, and populate active user state. Seed known-user records from distinct item/feedback chat IDs without copying feedback contents. Preserve existing item IDs and source uniqueness. Empty-history people initialize lazily. Feedback-only users get a user/settings record but no unnecessary list. There is no way to reconstruct the identity of a historical empty-chat user from today's ID-only transport receipts; treat such an unrecognized recipient through the invitation path rather than promise prior bot usage can always be detected.
3. During mixed old/new deployments, old code may still write items without `list_id`. Either keep a temporary trigger that routes legacy writes to that owner's original list and rerun a final reconciliation, or use a short controlled maintenance response (503, allowing Telegram retries). **This v1 plan selects the short controlled maintenance approach**, documented before deployment. No mutation may be accepted without valid list routing during cutover. Do not assume the bot is offline while running DDL.
4. For modest verified size, perform the backfill transactionally within platform limits. If the preflight shows it cannot fit, write a resumable batched migration and revise the release task before proceeding. Verify owner/item counts, no missing list IDs, no orphan memberships, and original timestamps.
5. Switch to new readers/writers, disable ambiguous legacy mutating callbacks, validate locally and with authorized live test accounts. Reopen normal webhook processing only after integrity checks. Do not send migration-wide onboarding messages or pins to everyone; repair/create UI lazily when they next interact.
6. Do not roll back to old per-chat code after shared-list writes: it can expose or route data incorrectly. Before new writes, rollback may restore the private snapshot; afterward prefer a forward fix or maintenance mode. Restoring a snapshot can lose later writes and requires an explicit recovery decision.

## 8. Verification and implementation gate

Unit/SQLite tests cover AC-01–18 and real concurrent connections for caps/revocation/replay. Integration runs production Python in workerd with actual local D1, mocked outbound Telegram, all migrations and failure injection. API tests inspect pin/edit/unpin payloads and recipient routing. Manual two-account Telegram checks validate independent active choices, person selection, pin visibility, link start/join, leave, and revocation; keep real data out of fixtures.

Add migration fixtures for legacy active/completed/oversized/empty users; mutation failures between SQL steps and after Telegram acceptance; expired invitations before cleanup; deleted status messages; blocked recipients; wrong accounts; canceled dialogs; full membership/list caps; and feedback during onboarding. Verify query plans and row/query counts against worst allowed sizes.

Implementation and deployment were authorized by the owner. Local tests and the live owner-only check are recorded separately in [verification.md](verification.md); no two-human client run is claimed.

## 9. Implementation decisions and evidence — October 18

The logical requirements are unchanged. `migrations/0004_multiple_lists.sql` implements the schema and a single `AFTER INSERT` operation trigger. `src/lists.py` submits a compact operation to that trigger, which validates membership/context/limits, applies the mutation and finalizes its receipt in one SQLite transaction. This selects the plan's single-statement alternative instead of coordinating a longer application batch. JSON payloads containing item/name inputs are cleared inside the same transaction, before commit; only bounded result metadata and source identifiers persist. Database-enforced limits live together in this migration; future changes need a new forward migration and matching UI text.

`src/list_bot.py` implements navigation, explicit management dialogs, the person picker, confirmations, targeted links, shared-list actions, and status repair. `src/bot.py` retains the feedback/transport behavior and composes it with the new UI/store. Every item/member/invitation read checks current access in that SQL statement, including a tested revocation between context lookup and item read.

The migration adds a nullable physical `items.list_id` column for a safe expansion, backfills every item, then enforces required list IDs through `items_require_list`. The trigger rejects legacy inserts without routing. The deployment's maintenance Worker prevents all shopping and scheduled mutations across the backfill; a private D1 export is restored locally and its item count/identifier/timestamp totals verified before migration. Post-migration checks verify those totals, ownership, references and foreign keys before releasing maintenance. Cached recovery exports are eligible for pruning after seven days on later deployments; this is not a guaranteed deletion timer on a powered-off local computer.

Local validation currently includes 66 tests, actual workerd/D1 flows, a deleted-status-message replacement through the production Telegram adapter, quota races on independent SQLite connections, rollback after an injected item failure, and worst permitted add/callback sizes. The 20-item path is below 35 application D1 statements. Direct production CPU profiling and two human Telegram clients remain distinct release observations; successful Free-plan processing alone is not a CPU measurement.

Migration `0005_share_replay_quota.sql` fixes a regression found by a new failing acceptance test: repeat shares to an existing member must not consume the new-share limit, and repeat pending shares must preserve the existing token. The trigger was replaced with a forward migration through maintenance; the earlier applied `0004` remains unchanged. Final unit count: 66; local Worker/D1 and production activation passed.
