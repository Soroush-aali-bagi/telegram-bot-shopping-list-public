"""Local-only Worker fixture. The runner stages this outside production sources."""
import json
from urllib.parse import urlsplit
from workers import Response
import entry

calls = []


async def fake_fetch(url, options):
    payload = json.loads(options.body)
    calls.append({"method": url.rsplit("/", 1)[-1], "payload": payload})
    # Exercise the production Telegram HTTP serialization and response parser.
    return Response.json({"ok": True, "result": {"message_id": 100}})


entry.fetch = fake_fetch


class Default(entry.Default):
    async def fetch(self, request):
        if urlsplit(request.url).path == "/__test/calls":
            return Response.json(calls)
        return await super().fetch(request)
