# Feature 001 verification

October 18, 2026. This records observations, not additional requirements.

## Implemented behavior

Named lists, independent remembered active choices, private pinned status, creator-managed sharing/removal/renaming/deletion, recipient sharing preferences, target-bound invitation links, revision-bound seven-day Undo, guarded retries, limits, migration and bounded cleanup are implemented. The existing bot and free Cloudflare architecture are used.

The three confirmed owner decisions remain: 5 owned lists, 10 lists total, 5 people per list; immediate sharing for eligible known users; creator-only management. Feedback remains a separate private feature.

## Automated evidence

- **66 tests pass** with `python -m unittest discover -s tests -q`, using the project environment. Prior shopping, feedback and deployment checks remain included.
- Acceptance tests were introduced before the new list module existed and initially failed. Additional race/failure tests drove fixes, including a repeated-sharing quota regression found during final review.
- Eight simultaneous SQLite connections cannot create more than five owned lists. Total-membership limits, reserved invitation seats, exact 200-item/list and rolling person limits, and no partial grocery batch are checked.
- Injecting a failure during item insertion rolls back the default list, membership, all items, and business receipt together. A retry after switching cannot add the original groceries to the new list.
- Source names/text are absent from committed receipt payloads. Wrong-account, expired, revoked, replaced and consumed invitations cannot grant access. Repeated existing memberships/pending invitations neither consume new-share quota nor replace the current invite token.
- Revocation inserted between a context read and an item read returns no items or count. Creator-only management, separate private-chat identity, stale buttons, revision-bound Undo and delayed-cleanup expiry are checked.
- Legacy migration preserves item IDs, text/state and original timestamps, seeds feedback-only identities without extra lists, requires a list for future item inserts, and uses the active-item index. Deletion keeps live lists and drains deleted data in bounded chunks.
- The maximum accepted 20-item first-use path uses **14 application D1 statements**, below the plan's 35-statement budget. Compact callback payloads stay within Telegram's 64-byte bound; long Unicode item views remain within message limits.

## Actual local runtime

The Python Worker build passes. `python tests/integration/run.py` stages current production modules inside workerd with a real disposable D1 database and all migrations. Only outbound Telegram responses are mocked.

It passes health and webhook authentication, add/list/purchase/Undo, duplicate delivery, named list creation/switching, stale and legacy buttons, normal/deleted pin handling through the production adapter, person selection and sharing confirmation, shared items, member removal, targeted invitation startup, wrong-account rejection, deletion, feedback limits/notifications, scheduled feedback retries, and daily cleanup.

Synthetic accounts exist only in the local fixture; they are not contacted as real Telegram users.

## Production evidence

- Cloudflare access initially rejected one aggregate query; the existing OAuth login and configured account/database were verified and a read-only retry succeeded. No new credential or paid service was needed.
- Before the first cutover, production contained **16 shopping rows**. The new Worker was confirmed in maintenance mode before backfill. A private D1 export was restored in a local SQLite database and checked before proceeding.
- Migration `0004_multiple_lists.sql` applied successfully. Original item count, ID totals, creation/completion timestamps, owner memberships, active pointers and foreign-key integrity were verified before maintenance was released. The webhook resumed with the expected HTTPS URL and health checks passed.
- The authorized owner-only live check created a clearly labelled temporary named list through the Worker, confirmed Telegram's pinned-message state, applied a 20-item test operation against that exact list/context, replayed its source update through the Worker without duplicating items, rendered the list, and deleted it through the real confirmation handler. Explicit list/context routing kept test items out of the owner's original lists.
- The check restored the owner's original active list and confirmed a healthy webhook with zero pending updates and no delivery error. Temporary deleted-list data follows the normal bounded cleanup policy; no unrelated list or recipient was used.
- `0005_share_replay_quota.sql` was applied successfully through the same maintenance/export/restore/integrity procedure. It excludes existing-member no-ops from new-share counts and preserves existing pending tokens until explicit regeneration. The corrected UI was deployed, health/authenticated processing passed, and the expected Telegram webhook was activated.

The follow-up pinned-message wording change puts “New items you send go here.” in parentheses. All 66 unit tests passed again; deployment health/authenticated processing and webhook registration passed. The owner's existing pin was refreshed through the authenticated `/pin` handler and its exact parenthesized wording was verified through Telegram's `getChat` API.

## Coverage and remaining observations

| Acceptance | Evidence |
| --- | --- |
| AC-01–03 | Unit/SQLite, local Worker/D1, owner-chat named-list creation and persistence |
| AC-04 | Unit pin-failure handling, actual local adapter replacement, live Telegram pinned-message confirmation |
| AC-05–09 | Unit/SQLite and local Worker/D1 with synthetic recipients |
| AC-10–12 | Revision/expiry tests, read-revocation race, local shared shopping and member removal |
| AC-13 | Bounded purge tests, local and owner-chat confirmed deletion |
| AC-14–15 | Concurrent caps, exact boundary tests, injected rollback, operation replay and repeated-sharing regression |
| AC-16–18 | Local shared refresh/no fanout, cleanup, feedback separation and previous regressions |

No two-human Telegram-client session was observed. Person-picker appearance, visibility of the pinned banner on each client and a real partner's join/leave experience remain manual observations; API support and routing are tested. No claim of continuous live synchronization or exactly-once Telegram replies is made.

Direct production CPU profiling and complete worst-load read/write headroom measurement were not performed. Real Free-plan Worker processing succeeded, which is a useful operating check but not a CPU measurement. Keep the existing free-plan limits and bounded work; inspect account metrics as actual usage grows.

Private recovery exports stay ignored under `.cache/backups`; subsequent deployments prune exports older than seven days. This is not an active deletion timer while the local computer is off. After shared writes, old per-chat code is not a safe rollback; prefer a forward fix or maintenance mode.
