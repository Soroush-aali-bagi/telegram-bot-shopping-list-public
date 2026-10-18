"""Local-only Worker fixture. The runner stages this outside production sources."""
import json
from urllib.parse import urlsplit
from workers import Response
import entry

calls = []
fail_alert = False
fail_status_edit = False
message_counter = 100


async def fake_fetch(url, options):
    global fail_alert, fail_status_edit, message_counter
    payload = json.loads(options.body)
    calls.append({"method": url.rsplit("/", 1)[-1], "payload": payload})
    method=url.rsplit('/',1)[-1]
    if fail_status_edit and method=='editMessageText' and payload.get('text','').startswith('📍'):
        fail_status_edit=False
        return Response.json({'ok':False,'error_code':400,'description':'message to edit not found'})
    if fail_alert and payload.get("chat_id") == 999:
        fail_alert = False
        return Response.json({"ok": False, "error_code": 429, "description": "Local test rate limit"})
    # Exercise the production Telegram HTTP serialization and response parser.
    if method=='sendMessage':
        message_counter+=1
    return Response.json({"ok": True, "result": {"message_id": payload.get('message_id',message_counter)}})


entry.fetch = fake_fetch


class Default(entry.Default):
    async def fetch(self, request):
        global fail_alert, fail_status_edit
        if urlsplit(request.url).path == "/__test/calls":
            return Response.json(calls)
        if urlsplit(request.url).path == "/__test/fail-alert":
            fail_alert = True
            return Response("OK")
        if urlsplit(request.url).path == '/__test/delete-status':
            fail_status_edit=True
            return Response('OK')
        if urlsplit(request.url).path == "/__test/retry-ready":
            await entry.D1(self.env.DB).query("UPDATE feedback SET notification_retry_at = 0 WHERE notified_at IS NULL")
            return Response("OK")
        return await super().fetch(request)
