# Tour of the deployed Cloudflare resources

Use this lesson to inspect your own deployment from the Cloudflare dashboard.

## The two cloud resources

| Resource | Responsibility |
| --- | --- |
| Worker | Executes the Python request handler and calls Telegram |
| D1 database | Stores lists, shopping items, feedback, and delivery receipts |

The resources share a name but are separate services. The Worker can be redeployed without replacing the database.

Find the Worker hostname under **Domains & Routes** and append `/webhook` for the Telegram webhook endpoint. The D1 database ID appears on the database's overview page.

## Find them in the dashboard

Sign in to the [Cloudflare dashboard](https://dash.cloudflare.com) with the account you used to deploy the bot.

1. Open Workers & Pages and select the Worker named in your local `wrangler.jsonc`.
2. Inspect the Bindings tab: DB points to the D1 database above.
3. Inspect Settings for Domains & Routes, Variables and Secrets, and scheduled triggers. The Worker has TELEGRAM_BOT_TOKEN and WEBHOOK_SECRET secret bindings and an ALLOWED_USER_IDS plain-text binding.
4. Open the D1 SQL database page, select the same resource name, and open Console. A read-only query you can run is:

   ```sql
   SELECT id, name, completed_at
   FROM items
   ORDER BY id
   LIMIT 20;
   ```

5. Open the Workers plan page to confirm the account's current subscription and inspect usage. Runtime resource access and billing access are separate permissions; the current CLI credentials cannot read account subscriptions.

Official dashboard entry points: [Workers & Pages](https://dash.cloudflare.com/?to=/:account/workers-and-pages), [D1](https://dash.cloudflare.com/?to=/:account/workers/d1).

## How the configuration maps to the cloud

Open wrangler.jsonc in the project root:

- name: identifies the Worker to deploy.
- main: src/entry.py, the Python entrypoint uploaded with its imports.
- compatibility_flags: python_workers enables Python execution.
- workers_dev: true enables the provided workers.dev endpoint.
- account_id: selects your Cloudflare account.
- d1_databases: attaches the existing D1 UUID under the runtime variable name DB.
- migrations_dir: identifies the SQL schema changes applied by deployment tooling.
- triggers.crons: runs the cleanup handler daily at 03:17 UTC.

With binding name DB, Python accesses the database as self.env.DB. Cloudflare supplies this object; our code does not construct a database hostname/password connection string.

The deployment script creates or reuses D1, applies migrations remotely, uploads the Worker, uploads secrets, checks readiness, and configures Telegram's setWebhook to point to the Worker endpoint.

## Hosting model

Cloudflare provides the HTTP listener, TLS, routing, and execution infrastructure. Our Default.fetch handler runs when requests arrive. Python executes through Pyodide, CPython compiled to WebAssembly, inside the Workers runtime. The local ThreadingHTTPServer used in the previous lesson is replaced by this hosting interface.

D1 is durable storage separate from the request handler. The in-memory store in lesson 3 was process-local learning state, while the live bot stores its actual lists in D1.

## Free allowances

Cloudflare publishes these Workers Free allowances:

| Meter | Free allowance |
| --- | --- |
| Worker requests | 100,000/day |
| Worker CPU | 10 ms/invocation |
| D1 rows read | 5 million/day |
| D1 rows written | 100,000/day |
| D1 storage | 5 GB/account, maximum 500 MB/database |

CPU time measures active computation, not the entire elapsed wait for network requests. D1 row reads measure rows scanned, not simply the number of SQL queries; indexes therefore affect both performance and quota usage.

Free allowances are shared by relevant applications in the same account. D1 rejects operations after its Free read/write quotas are exhausted until the daily reset. The account's subscription page is authoritative for whether the account is Free or Paid. No paid-plan upgrade was performed by this project's deployment script.

References: [Workers pricing](https://developers.cloudflare.com/workers/platform/pricing/), [D1 pricing](https://developers.cloudflare.com/d1/platform/pricing/), [D1 limits](https://developers.cloudflare.com/d1/platform/limits/), [Python runtime](https://developers.cloudflare.com/workers/languages/python/how-python-workers-work/), [D1 bindings and dashboard setup](https://developers.cloudflare.com/d1/get-started/).
