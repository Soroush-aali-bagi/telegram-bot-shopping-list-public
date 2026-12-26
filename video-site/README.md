# Free video player

The owner requested removal after sharing. The `v` Worker has been deleted from Cloudflare. The player, MP4, poster, and short-link destination were verified to return HTTP 404; the shopping bot remains healthy. Source and private local media are retained locally. Deploy again only if the owner requests publication.

A separate Cloudflare Workers Free deployment serves one public video. The root page contains only a native video player. It uses the existing account, preserves the account subdomain and bot configuration, and does not need R2, a purchased domain, a paid plan, a database, or an upload service.

The personal MP4 and poster are deliberately ignored by Git. Put the prepared H.264/AAC MP4 at `video-site/public/video.mp4` and a representative JPEG at `video-site/public/poster.jpg`. The deployment refuses a missing, empty, or oversized video. Keep the MP4 below 25 MiB; encode it with fast start so metadata is available before the download completes. Preserve the original privately.

From the repository root:

```powershell
node --test video-site/worker.test.mjs
node node_modules/wrangler/bin/wrangler.js deploy --config video-site/wrangler.json --dry-run
python scripts/deploy.py --video-site
```

The deployment option reuses `load_environment()` and the existing Cloudflare API credentials or cached Wrangler login. It deploys only the independent `v` Worker, without bot activation, migration, secret upload, or webhook changes. It supplies the actual MP4 byte count as the nonsecret `VIDEO_BYTES` binding because internal asset responses may omit Content-Length. For local preview of a replacement video, update that binding in `video-site/wrangler.json` too. Use the project-local Python environment if the system Python lacks dotenv. Its compatibility date matches the locally installed runtime.

HTML and poster requests use free static asset serving. Video GET/HEAD requests invoke a streaming byte-range adapter to support seeking and Safari. These requests share the account's 100,000 daily Free Worker request allowance with the bot and any other Workers; one play can involve several requests. If the allowance is exceeded, requests can fail until reset. This setup does not enroll the account in paid usage. Range requests stream from a full internal asset response, so seeking near the end reads and discards the prefix rather than creating another stored copy. No application analytics or request logs are enabled.

The video persists until explicitly replaced or the deployment is removed; no automatic expiry is configured. Anyone with the player or video URL can view and save it. Search indexing is discouraged with headers and metadata, which is not access control. Old asset versions and provider recovery copies have separate lifecycles.

Create a free short URL only after the player is live, using the documented is.gd HTTPS API with `format=json`, `url=<player URL>` and no optional statistics. Verify its redirect reaches the player. The redirect depends on is.gd; retain the Cloudflare address as a fallback. Short-link creation is a one-time owner action, not a request-time API dependency. The default player waits for a tap to play with sound.

Design, requirements and acceptance evidence: `specs/002-video-share/`.
