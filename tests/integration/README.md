# Local Cloudflare integration check

Run after `npm ci` and `uv run pywrangler deploy --dry-run`:

```powershell
python tests/integration/run.py
```

The runner stages production Python files and the test fixture in `.cache/integration`, starts Wrangler on port 8797, and executes webhook requests against workerd and a separate local D1 database. Only outbound Telegram HTTP responses are mocked. The fixture is never included in the production Worker sources. No Cloudflare login or real Telegram token is needed.

The fixture stores synthetic API calls at `/__test/calls` for assertions. It resets only its own disposable database and shuts down its server at the end. Runtime diagnostics are in `.cache/integration/runtime.log`.

Feedback checks cover the command/reply flow, rolling per-person limits, independent users, duplicate deliveries, and shopping-list separation. All SQL migrations are applied to the disposable database.

Owner alerts use the synthetic private recipient `999`. The fixture can fail one alert and make its retry due through local-only test endpoints, then exercises the real five-minute scheduled handler and D1 notification claims. These fixture endpoints are never included in production sources.
