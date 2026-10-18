# Multiple shopping lists and sharing

Feature: 001 · Version: 1.1 · Updated: October 18, 2026

Status: implemented and deployed October 18, 2026. Local acceptance and an authorized owner-chat production check passed. Two-human Telegram-client observations remain unperformed; see [verification evidence](verification.md). The three product decisions below are confirmed by the owner. Other defaults are explicitly identified.

Read [the technical plan](plan.md) and [the implementation checklist](tasks.md) alongside this document. This document defines behavior; the plan defines the proposed implementation. Requirement IDs connect them to acceptance tests.

## 1. Outcome and scope

Each person can keep several named shopping lists, choose where new groceries go, and share individual lists with other people. People continue using separate private conversations with the existing bot. A shared list is one set of items, accessible from several private conversations.

Include creation, naming, switching, current-list visibility, sharing, leaving, removing members, renaming, deletion, migration, and free-tier safeguards. Preserve grocery entry, pagination, marking purchases, Undo, and feedback.

Exclude Telegram group chats, another bot, a website, ownership transfer, administrator roles, view-only members, list copying/merging, item reassignment between lists, purchase history, and automatic live synchronization of every member's messages. These require another specification if requested.

## 2. Decision record

| ID | Decision | Status |
| --- | --- | --- |
| D1 | Add a selected person immediately if they already use the bot and permit automatic sharing. Offer leaving and disabling future automatic additions. | Confirmed by owner |
| D2 | At most 5 owned lists and 10 accessible lists total per person; at most 5 people per list, including its creator. | Confirmed by owner |
| D3 | Only the creator manages the name, membership, and deletion. Every member can add items, mark purchases, and Undo purchases. | Confirmed by owner |
| D4 | One remembered active list per person; one person's switch never changes another person's active list. | Design default |
| D5 | One pinned current-list status message per private conversation, plus list names on shopping responses. Pinning is a convenience, never a condition for saving items. | Design default |
| D6 | Share by Telegram's person picker, using a numeric user ID. A person new to the bot receives a targeted invitation link from the creator and must press Start once. | Telegram constraint and design default |
| D7 | Refresh shared content on demand. Do not send every item change to every member. Notify about sharing and access changes on a best-effort basis. | Design default protecting clarity and free resources |
| D8 | Explicit confirmation is required to delete a list for everyone. No automatic expiry of live lists or unfinished groceries. | Design default |

Defaults are part of this proposed v1 scope. Revise them in these documents before implementation if the owner requests a different behavior. No unresolved blocking product questions remain after D1–D3 were answered.

## 3. User journeys

### First use and existing users

**FR-01 — First list.** A new person sees **Create a list** and **Use “My shopping list”**. Creating asks for a name. If they simply send groceries before creating a list, create “My shopping list” and add those groceries atomically; do not discard or mistake them for a name. Do not force a naming tutorial before useful shopping.

An invitation-start action is processed before this default-list fallback: someone joining a shared list need not create an unnecessary empty personal list.

**FR-02 — Preserve existing lists.** Existing items become one creator-owned “My shopping list” per legacy owner. Preserve item IDs, names, original creation times, completed state, and remaining Undo time. No existing list is shared automatically. Someone whose empty list leaves no item rows receives their default list lazily on their next shopping interaction.

### Create, choose, and remember

**FR-03 — Named lists.** `/newlist` and **New list** create a list, make it active for its creator, and display it. Names contain 1–40 visible Unicode characters after normalization; support Persian, emoji, and meaningful joining characters. Reject names consisting of whitespace or controls. Show names as plain text.

Prevent equivalent names among the same creator's live lists after Unicode normalization and case-folding. Two different creators may use the same name; the chooser distinguishes these with a short creator display label. Labels and names are never authorization identifiers.

Name prompts require an explicit reply or command argument, expire after 15 minutes, and support `/cancel`. Closing a prompt leaves ordinary groceries directed to the current list. Another command supersedes a pending management prompt safely. If its context changed, reject the reply with a restart instruction rather than interpreting it as groceries.

**FR-04 — Chooser.** `/lists` and **Switch lists** show accessible lists, **✓ Active**, and **Owned / Shared** labels, plus **New list**. Show up to 10 entries with bounded pagination if needed. Do not display inaccessible lists or search other people's accounts.

**FR-05 — Active list.** Persist the choice across days, devices, and Worker restarts. A successful switch sends a fresh named list view, for example:

> 🛒 Home Shopping List — active
>
> 3 items
>
> New items you send will go to this list.

Ordinary text and `/add` target this person's active list at the time the operation is committed. Add confirmations, list views, and purchase/Undo replies identify the affected list. The **Show my list** / `/list` heading surrounds the list name with double quotation marks, for example `🛒 Shopping list: "Home Shopping List" · 3 items`. Feedback remains a separate feature.

**FR-06 — Persistent indicator.** Maintain one bot-owned status message:

> 📍 Active list: Home Shopping List
>
> (New items you send go here.)
>
> [Open list] [Switch lists]

Pin it after creation; edit that same message on a switch instead of accumulating pins. Avoid live item counts in this status so every purchase does not require another edit. Preserve pins unrelated to this feature; never call an unpin-all method.

If editing fails because the status was deleted, replace it and pin the replacement when possible. If pinning fails or a user dismisses the pin, continue normally. `/current` displays current context and `/pin` explicitly restores the indicator; `/pin off` stops automatic pin attempts and unpins only the known indicator. Static **Show my list** and **Switch lists** buttons remain available. Telegram clients can hide pins, and reopening a chat does not itself generate a normal bot update: always-visible client UI cannot be guaranteed.

**FR-07 — Safe old messages.** Every new mutating button identifies its list, item if applicable, and the viewer's active-context version. It must never silently act on whichever list happens to be active later. If the person has switched, show “This message belongs to another list. Open it to continue,” with a safe switch/open action; do not purchase or Undo anything. Revalidate access when that action is selected. Pre-feature buttons request a fresh `/list` instead of mutating items through an ambiguous legacy payload.

### Share a list

**FR-08 — Select the actual person.** The creator opens **Manage → Share** or `/share` for the active list, then **Choose a person**. Use Telegram's private-chat person selector for one human account at a time. Bind the selection to the requesting creator, list, prompt, and its 15-minute expiry. Do not treat an arbitrary typed `@username`, phone number, forwarded name, or message-body ID as verified identity. No global username directory is introduced.

Show a confirmation identifying the selected account and list before granting access. Display names help the creator check their selection but are not identity proof. Self-sharing and repeat sharing with an existing member are harmless no-ops. Non-creators cannot grant access.

**FR-09 — Existing bot user.** After creator confirmation, grant membership immediately when recipient policy and all limits allow it. Best-effort send the recipient:

> A list was shared with you: Home Shopping List
>
> [Open list] [Leave] [Sharing settings]

Do not switch an already valid active list. The new list appears under `/lists` without an acceptance step. If there is no current list, it may become the recipient's first accessible list. Only this list is shared; other lists, private conversations, and feedback remain private.

**FR-10 — New or protected recipient.** The bot cannot initiate a new private conversation solely from a selected ID. Create a recipient-bound, single-use invitation lasting 7 days and give the creator a link to send personally. The bot never messages third parties through the creator's account.

The selected person opens the link and presses Start. That explicit action joins and opens the list after an access/limits check. A forwarded link opened by another account grants no access and reveals no list name or membership. Expired/revoked/used links show a generic explanation and do not create lists accidentally. Membership for the same person is idempotent on retries.

If someone disabled automatic additions, use the same targeted invitation path even if they already use the bot. Starting the bot normally, without the invitation, does not silently accept pending invitations. A creator can revoke/reissue a pending invitation. Reissuing replaces the earlier token.

**FR-11 — Recipient control.** `/settings` includes **Allow automatic shared lists**, enabled initially per D1. A recipient can leave a shared list, or choose **Leave and stop automatic additions**, which turns this preference off for all creators. Explain this global effect before confirming. Turning it off does not remove other existing memberships; future targeted invitations still require an explicit open/Start action. A blocked bot is not evidence of account deletion or consent to remove its lists.

### Collaborate and manage

**FR-12 — Shared items.** Every current member can view, add, mark bought, and Undo an eligible purchase. A shared item is stored once. Two people buying the same item produce one state change, without extending its retention each time. Anyone can Undo a purchase within 7 days; an older Undo cannot reverse a later buy/Undo/buy cycle.

**FR-13 — Freshness.** `/list`, Refresh, and all mutations use authoritative database state. Another person's already-sent message may be stale until refreshed; label shared views “Shared list · Refresh for updates.” No periodic polling, bulk item-change notifications, or promise of real-time screen synchronization. Changing a stale item produces a current view and a harmless “Already bought”/“No longer available” result where appropriate.

**FR-14 — Management permissions.** Creator: rename, share, inspect members, revoke invitations, remove members, and delete the list. Member: shopping actions and leaving only. Show the creator label and member count in management; do not display raw Telegram IDs, phone numbers, or other members' unrelated lists. Removing a member never removes groceries they contributed.

**FR-15 — Leaving and revocation.** A creator cannot leave their own list in v1; offer deletion, without automatic ownership transfer. Removal/leaving immediately revokes database access, invalidates prompts and old buttons, and selects a deterministic valid fallback: oldest owned list, otherwise oldest joined list, otherwise none. Repair the affected person's status message best-effort and again on their next interaction. Previous Telegram messages cannot be guaranteed erased from devices or forwarded copies.

**FR-16 — Deletion.** Only the creator can delete, after a confirmation showing list name, active item count, and number of affected people: “Delete this list for everyone?” Cancel is safe and confirmations expire after 15 minutes. Recheck creator authority and list identity at confirmation time. Revoke access and invitations immediately; no implicit merge or migration of items to another list. Delete underlying data in bounded cleanup batches. Tell the creator this action cannot be undone through the bot. Inactive/unopened lists are never deleted just to reduce storage.

## 4. Limits and lifecycle

**FR-17 — Limits.** Ownership and total membership limits apply together. Owned lists count toward the total. List capacity includes the creator and unexpired invitation reservations, to avoid promising unavailable places. A pending invitation does not consume the recipient's total until joining; joining can therefore fail if they reached their limit. Existing member / same-update retries consume no additional quota. Enforce caps atomically, not with a separate count-then-write race.

Additional design defaults: 200 active items per list; existing 20 items/message and 160 characters/item; 200 accepted new items per person per rolling day across all lists; 5 list creations and 10 share attempts per creator per rolling day; one pending invitation per list/recipient. Invitation retries by the same update do not consume another attempt. Initial migration is exempt from new quotas, and grandfathered oversized lists permit reading/buying but reject additions until below the cap. Set constants centrally; do not raise provider plans to accommodate abuse.

**FR-18 — Retention.** Live lists, memberships, settings, and unfinished items persist because they are required for ongoing use. Purchased items and transport/business-operation receipts expire after 7 days. Enforce Undo expiry in the mutation, independently of cleanup timing. Invitations expire after 7 days; dialog context after 15 minutes. Daily cleanup is indexed and bounded. Deleted-list data is inaccessible immediately and physically removed incrementally; do not retain names in an indefinite deletion log. Existing 30-day feedback and bounded feedback-notification retry behavior stay unchanged, including omission of retention wording from feedback UI.

**FR-19 — Authorization and privacy.** Verify authenticated Telegram private-chat sender identity first, then live membership and creator permissions in every read/write. Callback IDs, invitation tokens, cached panels, and active-list pointers are never sufficient authorization. All queries are bound. Revocation must win over a later operation; a mutation already committed before revocation may remain. No global user browsing, plaintext invitation-token storage, public feedback reader, or content logging.

**FR-20 — Reliability and resource safety.** A retried update cannot add items to another list after a switch, duplicate a list/membership, reuse a consumed invitation, bypass a quota, or repeat deletion. Database mutation and its business receipt commit together. A failed acknowledgement can repeat a Telegram response, but cannot repeat the business mutation. Pin/notification failures do not undo successful shopping. Stay on the current free Worker/D1 architecture with bounded work and no new recurring service.

## 5. Command and button contract

| Entry point | Result |
| --- | --- |
| `/start`, `/help` | Existing help plus named-list navigation; preserve invitation `/start` handling priority |
| `/list`, Show my list | Current active list and fresh items |
| `/lists`, Switch lists | Chooser with current-list marker |
| `/newlist [name]` | Creator-owned list, or explicit reply prompt |
| `/current` | Active-list name and navigation |
| `/pin`, `/pin off` | Restore/disable the bot's own current-list indicator |
| `/manage` | Management for current list, with role-appropriate actions |
| `/share` | Creator-only targeted person selection |
| `/rename [name]` | Creator-only rename or explicit reply prompt |
| `/leave` | Member leave flow; creators receive explanation |
| `/deletelist` | Creator-only deletion confirmation |
| `/settings`, `/cancel` | Automatic-sharing preference / cancel current dialog |
| `/add`, ordinary groceries, `/feedback` | Existing entry methods with the routing/separation rules above |

Commands are shortcuts; ordinary users should be able to use buttons. No typing database IDs is required. All user-provided names and feedback are rendered as data.

## 6. Acceptance scenarios

| Test ID | Given / When / Then | Requirements |
| --- | --- | --- |
| AC-01 | New person sends “milk”; exactly one default list and one item are created; named acknowledgement appears. A named first-list flow also works. | FR-01,03,20 |
| AC-02 | Existing person has active and purchased items; migration preserves IDs, state, timestamps and ownership; nothing is shared. | FR-02,18 |
| AC-03 | Create Home and Travel, switch to Travel, return days later; Travel remains active. Two people on Home can independently select different active lists. | FR-04,05 |
| AC-04 | Switch lists repeatedly; the same indicator is edited, unrelated pins stay intact. Pin denial/deletion/dismissal leaves named responses and navigation usable. | FR-06 |
| AC-05 | Tap a Home purchase/Undo button after switching to Travel; no item changes, and an explicit open/switch path is offered. Legacy buttons cannot mutate. | FR-07,19 |
| AC-06 | Creator confirms sharing with an existing bot user; membership is immediate, recipient's active choice is preserved, notification and leave/settings controls appear when delivery works. | FR-08,09,11 |
| AC-07 | Select someone new; the creator receives a targeted link. Only the selected account can join through it. Normal Start alone does not accept. | FR-10,19 |
| AC-08 | An invitation expires, is revoked/replaced, is forwarded, or is replayed; no unauthorized membership or list-name disclosure occurs. | FR-10,17,20 |
| AC-09 | Disable automatic additions, then another creator shares; require an explicit targeted invitation action; existing memberships stay intact. | FR-11 |
| AC-10 | Two members buy one item concurrently; one completion occurs. Undo and a second purchase make an older Undo ineffective. Purchases older than 7 days cannot be undone even with delayed cleanup. | FR-12,18,20 |
| AC-11 | Member tries to rename/share/remove/delete with forged callbacks; deny. Nonmember cannot read list or item names. | FR-14,19 |
| AC-12 | Member leaves/is removed while an action is in flight; access checks and transaction ordering are respected, future actions fail, items remain, and valid fallback context is restored. | FR-15,19 |
| AC-13 | Creator cancels/confirms deletion; cancel changes nothing; confirm revokes everyone immediately, expires invites, prevents stale-button resurrection, and schedules bounded erasure. | FR-16,18,20 |
| AC-14 | Concurrent create/share/join/add attempts reach each limit; never exceed it or partially add a rejected grocery batch. Retries and creator self-membership are counted correctly. | FR-17,20 |
| AC-15 | Item save succeeds but Telegram acknowledgement fails; retry after a list switch does not add duplicates or route to the new list. Equivalent retries for create/share/delete are also safe. | FR-20 |
| AC-16 | Shared member adds an item; another member sees it on Refresh; no all-member item-change broadcast occurs. Unauthorized users see nothing. | FR-13,19,20 |
| AC-17 | Cleanup sees expired prompts, invites, purchased items and deleted lists; work stays bounded, live lists remain, and failures reveal no personal content. | FR-18,20 |
| AC-18 | Feedback is submitted while a naming/share dialog is open; it remains feedback, owner notification behavior persists, and no feedback becomes a list name/item. | FR-03,20 |

## 7. Spec-driven change control

Before coding, read this spec, plan and checklist; resolve discovered contradictions in the documents first. Turn acceptance scenarios into failing tests, implement in dependency order, and update the traceability checklist with real evidence. A changed requirement requires a spec revision and corresponding test/task changes. Passing tests alone do not authorize deployment. The owner authorized implementation on October 18; earlier session authorization covers completion and deployment of the working bot. Subsequent specification-only requests still do not authorize implementation.
