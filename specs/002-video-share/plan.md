# Design

Use a separate Worker named `v` with a small static player page and an ignored local MP4. Keep the existing account subdomain unchanged because changing it would affect the bot. Use the existing deployment environment loader and cached Cloudflare login.

Cloudflare allows individual static assets up to 25 MiB. Static asset storage and asset requests are free. Video requests use a small Worker only to implement byte ranges, because Cloudflare documents that the static asset service may return a full response to Range requests. Stream the selected range without buffering the full file. Worker calls share the Free account's 100,000-request daily quota and 10 ms CPU allowance; exhaustion fails requests instead of enabling paid usage. HTML remains asset-first.

Compress locally using H.264 CRF encoding, preserve resolution/frame rate and audio, remove source metadata, and enable MP4 fast start. Check output size, duration, representative frames and decoding. If the first encode exceeds the asset limit, adjust compression before deploying.

Create the short URL using is.gd's documented HTTPS API without optional detailed statistics. Do not commit the personal media, thumbnails, source file path, or the short URL into repository documentation. Publishing is authorized by the owner's request to host and share this video.

Official references checked 2026-11-22:

- https://developers.cloudflare.com/workers/platform/limits/
- https://developers.cloudflare.com/workers/static-assets/billing-and-limitations/
- https://developers.cloudflare.com/workers/configuration/routing/workers-dev/
- https://is.gd/apishorteningreference.php
