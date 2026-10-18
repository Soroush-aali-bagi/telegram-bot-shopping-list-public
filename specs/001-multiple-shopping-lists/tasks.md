# Implementation checklist and traceability

Feature 001 · Version 1.0 · October 17, 2026

Status: implemented and deployed October 18. Automated and owner-only live checks are recorded in [verification.md](verification.md). Remaining manual-client and profiling observations remain visibly open below. The owner confirmed D1–D3.

## Gate 0 — Specification baseline

- [x] G0.1 Research Telegram pinning, user selection, bot-start constraints, invitations, and current free D1 limits; cite official sources in the plan.
- [x] G0.2 Record owner's choices for automatic sharing, list/member caps, and management rights (D1–D3).
- [x] G0.3 Specify onboarding, independent active state, pin fallback, stale-message rules, permissions, invitations, deletion, expiry and migration (FR-01–20).
- [x] G0.4 Define acceptance scenarios and map them to implementation work (AC-01–18).
- [x] G0.5 At the start of the implementation request, re-read the baseline, record requested revisions, and verify that implementation is authorized. Do not interpret this checklist as authorization.

## Gate 1 — Tests and schema before behavior

- [x] T1.1 Add failing migration tests for legacy active/completed items, IDs/timestamps, oversized users, empty users and source uniqueness (AC-02; FR-02,18).
- [x] T1.2 Add failing permission/cap tests: five owned, ten total, five people including invitations, creator membership, wrong private-chat sender, forged resource identifiers and existing allowlist behavior (AC-11, AC-14; FR-17,19).
- [x] T1.3 Write next-numbered forward schema/backfill migrations from the plan. Validate FK/index behavior and query plans locally. Do not modify prior applied migrations (T1.1–2 prerequisites).
- [x] T1.4 Add business-receipt tests for atomic all-or-nothing batches, receipt outcomes, concurrent duplicate requests, list switching before retry, deletion/recreation, and failures between statements (AC-14, AC-15; FR-20).
- [x] T1.5 Implement guarded store operations and receipt handling until T1.1–4 pass. Keep transport acknowledgements separate; preserve non-reusable IDs.

## Gate 2 — Personal multiple-list flows

- [x] T2.1 Tests first, then first/default list creation and legacy-user lazy initialization (AC-01, AC-02; FR-01–03).
- [x] T2.2 Tests first, then name validation, equivalent-name rules, chooser, persistent selection, per-person context version, explicit-reply management dialogs and cancellation (AC-03, AC-18; FR-03–05).
- [x] T2.3 Tests first, then named list/add/purchase responses and compact list-bound callback payloads. Expire legacy buttons safely (AC-05, AC-15; FR-05,07,20).
- [x] T2.4 Tests first, then one editable pinned status, pin preference, deleted-message replacement, version-safe repair and explicit `/current`/`/pin` fallbacks (AC-04; FR-06).

## Gate 3 — Sharing and member control

- [x] T3.1 Tests first, then owner-only management, recipient selection service-message handling and creator confirmation, bound to expiring dialog context (AC-06, AC-11, AC-18; FR-08,14).
- [x] T3.2 Tests first, then immediate membership for eligible known users, active-list preservation, recipient controls and global automatic-sharing setting (AC-06, AC-09; FR-09,11).
- [x] T3.3 Tests first, then target-bound hashed invitations, seat reservation, expiry, replacement/revocation, wrong-account behavior, explicit regeneration after lost link delivery, and transactional redemption (AC-07, AC-08, AC-14, AC-15; FR-10,17,19,20).
- [x] T3.4 Tests first, then leave/remove flows, owner-cannot-leave rule, deterministic fallback selection, prompt invalidation and best-effort status repair/notifications (AC-12; FR-15).
- [x] T3.5 Tests first, then shared shopping semantics, revision-bound Undo, seven-day Undo enforcement, concurrent buy/Undo/revoke behavior and on-demand freshness (AC-10, AC-12, AC-16; FR-12,13,18–20).

## Gate 4 — Lifecycle and resource checks

- [x] T4.1 Tests first, then creator-only confirmed deletion, immediate access revocation, nameless tombstones and bounded physical purge (AC-13; FR-16,18).
- [x] T4.2 Tests first, then daily indexed expiry of invitations/dialogs/receipts and deleted-list chunks. Verify active content is retained and feedback retry cron does not perform full cleanup (AC-17; FR-18,20).
- [x] T4.3 Tests first, then rolling item/create/share limits using compact business receipts; deletion/retries cannot reset/bypass counters (AC-14, AC-15; FR-17,20).
- [ ] T4.4 Measure worst-case allowed statement counts, query plans, rows read/written, callback sizes, response lengths and CPU. Document headroom and bounded cleanup backlog behavior; no paid upgrade (FR-20).

## Gate 5 — Integration and release readiness

- [x] T5.1 Extend local workerd/D1 fixture to cover AC-01–18, new bindings if any, transactional migrations, pin/notification failures and shared permissions. Mock only external Telegram calls.
- [x] T5.2 Run existing regression tests and new tests, locked Worker build and local integration; attach actual counts/results. Existing feedback notifications, retention and shopping workflows must still pass (AC-18).
- [x] T5.3 Review final change against every FR and AC; revise spec/plan/tests together for intentional changes. Update README/help/AGENTS accurately only when behavior is implemented.
- [x] T5.4 Prepare private backup/recovery evidence, aggregate migration preflight, maintenance/cutover procedure and forward-fix/rollback limits. No unguarded mixed-version writes.
- [ ] T5.5 After deployment authorization and preceding gates, deploy with the existing script, verify health/authentication/webhook and migration integrity, then conduct a narrow two-account Telegram acceptance run. Account participation must be authorized; never add uninvolved real people as test members.
- [x] T5.6 Record which checks were local, mocked, live, and observed on Telegram clients. Complete this checklist only with evidence; leave any unmet scenario visibly open.

T5.5 is partially complete: deployment, integrity, health/authentication/webhook and the owner-only live flow passed. The two-human/client run is unperformed. T4.4 has passing statement/query-plan/callback/response/bounded-cleanup checks; direct production CPU and full workload read/write profiling are unperformed. These are verification limitations, not missing list/sharing behavior.

## Coverage index

| Acceptance | Main tasks |
| --- | --- |
| AC-01, AC-02 | T1.1, T1.3, T2.1 |
| AC-03 | T2.2 |
| AC-04 | T2.4 |
| AC-05 | T2.3 |
| AC-06 | T3.1, T3.2 |
| AC-07, AC-08 | T3.3 |
| AC-09 | T3.2 |
| AC-10 | T3.5 |
| AC-11 | T1.2, T3.1 |
| AC-12 | T3.4, T3.5 |
| AC-13 | T4.1 |
| AC-14 | T1.2, T1.4, T3.3, T4.3 |
| AC-15 | T1.4, T2.3, T3.3, T4.3 |
| AC-16 | T3.5 |
| AC-17 | T4.2 |
| AC-18 | T2.2, T3.1, T5.2 |

Every acceptance scenario also passes through T5.1 and the T5.3 requirements review. Unsupported client UX or an unproven atomic SQL design is a failing readiness condition, not a reason to silently weaken the spec.

## Evidence recorded October 18

- Initial feature tests failed before the list layer existed. Current suite: 66 passing tests, including all prior feedback/shopping tests.
- Actual local workerd and D1 pass named lists, independent switching, pins/deleted-pin replacement, sharing, targeted invites/wrong-account rejection, removal, deletion and cleanup; only outbound Telegram is mocked.
- Migration fixture preserves old item IDs/state/timestamps and feedback-only identities. Eight independent SQLite connections cannot exceed five owned lists. Injected item failure rolls back list, items, membership and receipt together.
- Normal 20-item add stays under 35 application D1 statements; callback byte limits and indexed item queries pass. T4.4 remains open for complete runtime CPU/row-cost evidence.
- Production/review evidence is recorded in verification.md. T5.5 remains open only for the two-human/client observation; T4.4 retains the explicitly documented profiling limitations.
