"""Local-only Worker fixture. The runner stages this outside production sources."""
import json
from urllib.parse import urlsplit
from workers import Response
import entry

calls = []
fail_alert = False


async def fake_fetch(url, options):
    global fail_alert
    payload = json.loads(options.body)
    calls.append({"method": url.rsplit("/", 1)[-1], "payload": payload})
    if fail_alert and payload.get("chat_id") == 999:
        fail_alert = False
        return Response.json({"ok": False, "error_code": 429, "description": "Local test rate limit"})
    # Exercise the production Telegram HTTP serialization and response parser.
    return Response.json({"ok": True, "result": {"message_id": 100}})


entry.fetch = fake_fetch


class Default(entry.Default):
    async def fetch(self, request):
        global fail_alert
        if urlsplit(request.url).path == "/__test/calls":
            return Response.json(calls)
        if urlsplit(request.url).path == "/__test/fail-alert":
            fail_alert = True
            return Response("OK")
        if urlsplit(request.url).path == "/__test/retry-ready":
            await entry.D1(self.env.DB).query("UPDATE feedback SET notification_retry_at = 0 WHERE notified_at IS NULL")
            return Response("OK")
        return await super().fetch(request)
