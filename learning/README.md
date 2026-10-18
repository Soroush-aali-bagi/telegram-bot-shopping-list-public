# Rebuild the shopping bot, one lesson at a time

Learning scripts are separate from production. Lesson 1 only reads the bot's public identity through getMe. It does not alter the deployed webhook or shopping data.

## Route through the project

1. Bot identity, BotFather, tokens, HTTP requests, and JSON responses.
2. Incoming Telegram updates: messages, chat IDs, local webhooks, and replies.
3. Python shopping-list logic: add, list, remove; begin with local data.
4. Persistence: SQL tables, SQLite, D1, and per-chat lists.
5. Telegram buttons: callback data, removing items, refreshing messages, undo.
6. Hosting: Cloudflare Python Workers, WebAssembly, async handlers, bindings, and workers.dev.
7. Production setup: migrations, secrets, OAuth and API tokens, deployment, setWebhook, and health checks.
8. Reliability: retries, idempotency, pagination, tests, scheduled cleanup, quotas, and troubleshooting.

For lessons that receive messages or change webhook configuration, we will create a separate practice bot and separate storage. The existing live bot remains available for shopping.

## Lesson 1: talk to the Telegram API

From the project folder:

```powershell
uv run python learning/01_telegram_api.py
```

The script loads TELEGRAM_BOT_TOKEN from the existing project .env, sends a POST request to getMe, and prints Telegram's JSON response. Only the Telegram token is needed; Cloudflare credentials are not used in this lesson.

Notice these parts of the output:

- `ok`: whether Telegram accepted the request.
- `result.id`: the bot's numeric identifier.
- `result.is_bot`: whether this account is a bot.
- `result.username`: the public username, without the @ prefix.

Try changing `indent=2` to `indent=4` on the last line and running the script again. This changes how the JSON is displayed, not what Telegram returns.

Official references: [BotFather](https://core.telegram.org/bots/features#botfather), [getMe](https://core.telegram.org/bots/api#getme).

## Lesson 2: webhook transport and the Update contract

Run a local receiver in one terminal:

```powershell
python learning/02_webhook.py
```

Replay a representative Telegram update from another terminal:

```powershell
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8080/webhook -ContentType application/json -InFile learning/02_message.json | ConvertTo-Json
```

The response is a Telegram command: `{"method":"sendMessage","chat_id":123456,"text":"Received: milk"}`. The caller here is your replay client, so it prints the command. With a registered Telegram webhook, Telegram can execute a method returned in the webhook response. This local exercise performs no external requests and does not register or modify any real webhook.

Trace `WebhookHandler.do_POST` → `build_reply` → `respond`. The routing function has no HTTP or credential dependency; we can reuse it when moving to Cloudflare.

Important IDs:

| Field | Scope and purpose |
| --- | --- |
| `update_id` | Identifies an incoming update for this bot; later used to deduplicate retries |
| `message.message_id` | Identifies a message within its chat; used when editing that message |
| `message.chat.id` | Destination conversation for sendMessage and the key for our shopping lists |
| `message.from.id` | User who sent the message; authorization identity |

Chat and sender IDs happen to coincide in a private user chat. Group chat IDs identify the group, so they are distinct from sender IDs. Keep their roles separate in application logic.

There are two mutually exclusive delivery modes: polling via `getUpdates`, or webhook delivery to a public HTTPS endpoint configured using `setWebhook`. Our live bot uses webhooks. This loopback HTTP listener is only a replay target; it is not directly reachable by Telegram.

Telegram retries unsuccessful webhook responses. Design for duplicate delivery. This lesson intentionally leaves deduplication and durable state for later. We ignore supported but unhandled variants with HTTP 200; repeatedly requesting delivery of an unsupported variant would not add useful information.

Change the fixture text to `/start`, `/help`, or `/help@practice_bot` and replay it. Replace the message text with a `photo` field to observe a successful acknowledgement without an outbound command. The endpoint is unauthenticated and bound to loopback for local exercises; webhook authentication will be added before public hosting.

Our production implementation calls `sendMessage` separately and checks the Telegram API response. The shortcut demonstrated here cannot tell you whether Telegram successfully executed the returned method. We will move to the explicit API client when implementing persistence and delivery handling.

References: [getting updates](https://core.telegram.org/bots/api#getting-updates), [webhook response methods](https://core.telegram.org/bots/api#making-requests-when-getting-updates), [setWebhook](https://core.telegram.org/bots/api#setwebhook).

## Lesson 3: state and shopping-list operations

Start the new server:

```powershell
python learning/03_shopping_list.py
```

In a second PowerShell terminal, load and run the replay helper:

```powershell
. ./learning/03_replay.ps1
```

The replay adds milk and eggs, lists them, demonstrates isolation between two chat IDs, rejects removing another chat's item, and removes an item from the owning chat. It extracts the allocated item ID so rerunning it works with existing in-memory items.

The helper remains available after dot-sourcing:

```powershell
Send-LessonMessage 'bread' | ConvertTo-Json
Send-LessonMessage '/list' | ConvertTo-Json
Send-LessonMessage '/done 3' | ConvertTo-Json
Send-LessonMessage '/list' -ChatId 654321 | ConvertTo-Json
```

Use the actual item ID shown by `/list`; 3 is only an example.

### Design

- `shopping_core.py`: `Item`, `InMemoryStore`, and `ShoppingBot`. It has no dependency on HTTP, tokens, or Cloudflare.
- `03_shopping_list.py`: HTTP validation and serialization, with one injected bot instance shared across requests.
- The store is shaped as `chat_id → item_id → Item`. Names can repeat; IDs remain stable while the process runs. Removing milk does not renumber eggs.
- Store operations are guarded by a lock because ThreadingHTTPServer can run handlers concurrently. A list operation returns a snapshot of immutable Item objects. The lock provides process-local exclusion, not durable transactions or cross-process coordination.
- All names in a message are validated before adding any of them. Invalid input does not partially mutate the list.
- Removal always scopes the lookup to the caller's private chat. Both read and write operations must maintain this boundary.

### Observe the current limitations

Restarting the server loses the lists and resets ID allocation. Separate server processes would have separate stores. Moving a global Python dictionary to Workers would not create shared durable storage.

`update_id` is validated but not yet used for deduplication. Replaying the same add update twice creates two sets of items. Repeating a removal does not restore the item, though it reports the item is no longer present. These are different mutation semantics; locks alone do not provide delivery idempotency.

This local exercise returns the whole list as one message. A large list can exceed Telegram's message size limit. Pagination, delivery receipts, buttons, and undo are future lessons; the deployed bot already handles those concerns.

Next we will replace the store with SQLite, keeping the HTTP adapter and command behavior intact, then map the same SQL operations onto D1.

## Cloud resource tour

Before the SQLite lesson, see [CLOUD_TOUR.md](CLOUD_TOUR.md) for the exact deployed Worker and D1 database, dashboard locations, the meaning of wrangler.jsonc, and the published Free-plan allowances.

## Lesson 4: durable storage with SQLite

Requires Python 3.12+ for explicit `autocommit=False` and SQLite 3.38+ for the SQL used here. The Python installation in this workspace supports both.

```powershell
python learning/04_sqlite.py
```

In a second terminal, replay against port 8082:

```powershell
. ./learning/03_replay.ps1 -WebhookUrl http://127.0.0.1:8082/webhook
Send-LessonMessage 'bread' | ConvertTo-Json
Send-LessonMessage '/list' | ConvertTo-Json
```

Stop and restart the server in the first terminal. In the second terminal, call `/list` again without rerunning the add replay. Items and IDs remain because the store uses `.cache/learning/shopping.sqlite3`, a local lesson database independent of production D1.

Files to inspect:

- `04_schema.sql`: table, constraints, and the `(chat_id, id)` index.
- `sqlite_store.py`: implements the same `ShoppingStore` interface as the memory store.
- `shopping_core.py`: now declares the structural Protocol so the router can accept either backend.
- `webhook_server.py`: the existing HTTP adapter extracted for reuse; its behavior is unchanged.
- `04_sqlite.py`: constructs the SQLite backend and injects it into the same router/server.

Every add, list, and remove opens its own connection in the requesting thread. This preserves sqlite3's default thread-affinity rule. The connection uses explicit transaction mode. The context manager commits on normal exit and rolls back on exceptions; a finally block closes the connection.

An add containing several names is one transaction. A CHECK constraint failure midway through the batch rolls back earlier inserts. Router validation catches normal bad input first; database constraints also protect data written by other code paths.

Queries bind values using placeholders, and all item operations are scoped by chat_id. DELETE ... RETURNING scopes and removes the item in one SQL statement and returns the affected row. AUTOINCREMENT prevents reuse of committed IDs after physical deletion; ordinary INTEGER PRIMARY KEY would be sufficient if that property were not required.

The `(chat_id, id)` index supports list queries with WHERE chat_id = ? ORDER BY id. Inspect its use locally with:

```powershell
python -c "import sqlite3; c=sqlite3.connect('.cache/learning/shopping.sqlite3'); print(c.execute('EXPLAIN QUERY PLAN SELECT id, name FROM items WHERE chat_id = ? ORDER BY id', (123456,)).fetchall()); c.close()"
```

Run the meaningful storage checks:

```powershell
python learning/04_verify_storage.py
```

They check persistence in a separate Python process, ownership, rollback, literal SQL-like input, stable committed IDs, and concurrent database writers.

Persistence does not yet deduplicate Telegram delivery retries. The same add update still inserts twice. This schema intentionally precedes the production schema's source_update/source_index uniqueness and delivery receipts.

D1 uses SQLite-compatible SQL, but its Worker interface is asynchronous: prepare(sql).bind(values).all()/run() and batch(). The transaction boundary for multi-statement writes maps to a D1 batch; opening a local sqlite3 file in a Worker does not connect to D1. We will add a D1 binding and adapter in a later lesson.

References: [Python sqlite3 transactions](https://docs.python.org/3.13/library/sqlite3.html#transaction-control), [D1 Database and batch](https://developers.cloudflare.com/d1/worker-api/d1-database/).
