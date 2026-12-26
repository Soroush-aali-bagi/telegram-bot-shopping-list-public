# Tasks

- [x] V3: Write regression tests for full responses, bounded and suffix ranges, seeking past EOF, HEAD, methods, and missing assets before implementing the handler.
- [x] V1/V3: Implement the player and streaming range handler in a separate site.
- [x] V2: Compress the supplied video, verify size/decoding and compare representative frames.
- [x] V4: Add a deployment option using the existing environment loader and validate the build.
- [x] V3: Check the local workerd runtime with actual video assets; cover missing internal Content-Length in a regression test.
- [x] V4: Deploy only the video Worker on Free after the owner completed Cloudflare reauthentication.
- [x] V1/V3/V4: Verify live page, poster, video headers, initial/late/suffix ranges, invalid seeks, and existing bot health/webhook. Browser playback remains unverified because Windows browser automation is blocked by the tool's URL policy support; see verification.md.
- [x] V5: Create and verify a free short URL after publication; retain the public addresses in the private local deployment receipt.
- [x] Record operational instructions; keep personal media and generated files out of Git.
- [x] Later owner request: delete the independent video Worker, verify the player/media/short-link destination return 404, and confirm the shopping bot's health and webhook are unchanged.
