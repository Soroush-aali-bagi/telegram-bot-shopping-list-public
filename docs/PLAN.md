# Hosting research and implementation plan

Research checked October 12, 2026, against vendor documentation.

## Decision

Use **Cloudflare Python Workers + D1 on the Free plan**, receiving Telegram HTTPS webhooks at a free `workers.dev` address. No continuously running polling process, custom domain, or paid VM is needed.

| Option | Free hosting behavior | Persistent data | Fit |
| --- | --- | --- | --- |
| Cloudflare Workers + D1 | 100,000 requests/day; 10 ms CPU/request | D1: 5 million rows read/day, 100,000 rows written/day, 5 GB/account, 500 MB/database | Selected: small webhook handlers and indexed SQLite queries suit a personal bot |
| Render Free | Web services sleep after 15 idle minutes; waking takes about a minute | Local files are ephemeral; free Postgres expires after 30 days | Possible for experiments, less suitable for a persistent shopping list |
| Local Python polling | No hosting bill, but the computer must remain running | Local SQLite | Useful for development, does not provide independent hosting |

Sources: [Workers pricing](https://developers.cloudflare.com/workers/platform/pricing/), [Workers limits](https://developers.cloudflare.com/workers/platform/limits/), [D1 pricing](https://developers.cloudflare.com/d1/platform/pricing/), [D1 limits](https://developers.cloudflare.com/d1/platform/limits/), [Render Free](https://render.com/docs/free).

The expected personal usage is far below these quotas. Free limits are shared with other applications in the same Cloudflare account. Exceeding Free quotas causes requests or database operations to fail; keep the account on Free to avoid paid usage. No claim of unlimited service or permanent pricing is made. Python runtime startup and CPU behavior still need observation after real deployment.

## Python feasibility

Cloudflare supports Python through Pyodide/WebAssembly with a Workers SDK, bindings including D1, and `pywrangler` deployment. The Worker uses `python_workers` and Python's standard library; no heavy bot framework is needed. Direct Telegram HTTP calls avoid compatibility and dependency overhead.

Sources: [Python Workers](https://developers.cloudflare.com/workers/languages/python/), [Python bindings and FFI](https://developers.cloudflare.com/workers/languages/python/ffi/), [Python basics](https://developers.cloudflare.com/workers/languages/python/basics/).

Telegram's Bot API supports HTTPS webhooks, a shared secret header, callback buttons, message edits, and command menus. Non-success webhook responses are retried. The chosen workflow uses ordinary messages for additions and inline callback buttons for removal and undo.

Source: [Telegram Bot API](https://core.telegram.org/bots/api), especially `setWebhook`, `InlineKeyboardMarkup`, `answerCallbackQuery`, and `editMessageText`.

## Implementation sequence

1. Create the Python Worker, Wrangler config, and indexed D1 schema.
2. Implement text additions, multi-item additions, list pagination, removal buttons, and undo.
3. Restrict lists to their private chat owner; authenticate webhook requests and optionally allowlist user IDs.
4. Make retried additions and removals safe, and retain delivery receipts and undo tombstones for seven days.
5. Build deployment automation to provision D1, upload secrets, check health, and activate Telegram.
6. Verify the SQL and bot behavior locally; check the actual Python Worker build and local runtime.
7. Deploy and perform a real Telegram smoke test once the owner's bot token and Cloudflare login are available.

## Acceptance criteria

- Sending `milk, eggs` saves two items durably.
- `/list` displays all active items across navigable pages.
- Tapping milk removes it and refreshes the message; Undo restores it.
- A second chat cannot see or remove the first chat's items.
- Retrying an add after a Telegram outage does not duplicate data.
- Unauthorized webhook requests are rejected before database access.
- The deploy script prints the working Telegram link only after Worker health and webhook registration succeed.

Live acceptance requires account credentials. Local tests cannot establish that Telegram can reach a deployed Worker or verify live free-plan CPU usage.
