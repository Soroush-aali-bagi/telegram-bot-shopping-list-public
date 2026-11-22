# Verification

Local preparation completed 2026-11-22. Publication and short-link creation remain pending Cloudflare reauthentication.

- Source: 62,559,504 bytes, approximately 91 seconds, 1280 × 960, 30 fps, H.264/AAC.
- Encoded: 23,095,731 bytes (22.03 MiB), approximately 63% smaller, same resolution and frame rate, H.264 CRF 23 / slow preset, AAC 112 kbps, fast-start MP4, source metadata removed.
- The full video decoded successfully during an SSIM comparison against the source. Overall SSIM: 0.950242. A corresponding frame at 35 seconds was visually compared and remains close to the source, with some detail softened by compression. This is lossy encoding, not a guarantee of identical quality.
- 66 existing Python unit tests passed; after adding deployment guards, all 19 deployment tests passed, including the two new tests. The bot handlers and D1 bindings were not changed.
- All 17 Node regression tests passed, covering exact range contents, chunk boundaries, suffix and open ranges, clamping, unsatisfiable ranges, HEAD, If-Range, missing paths, methods, upstream cancellation, and asset responses with no Content-Length.
- The independent Worker dry-run build passed. Its only bindings are static assets and the nonsecret exact video byte count.
- Actual local workerd checks passed for the player page, Safari's initial two-byte probe, a late-file seek at byte 22,000,000, and HEAD metadata/body behavior. These are HTTP/runtime checks, not a Safari device test.
- The local runtime test caught that internal `ASSETS.fetch` responses can omit Content-Length, despite the external response having it. Deployment now supplies `VIDEO_BYTES`; this behavior is covered by a regression test.
- Before publication was attempted, the existing bot's live health endpoint returned 200 and its webhook configuration was saved privately for a later comparison. Publication did not reach an upload: Wrangler reported that the saved Cloudflare session was no longer authenticated. A login flow was opened for the owner. No bot activation, migration, webhook change, or R2 setup was invoked.
- Browser verification was attempted but the computer-use tool stopped because URL policy enforcement is unsupported for the available Windows browser. No browser playback success is claimed.

After authentication, deploy using `python scripts/deploy.py --video-site`, verify the public player and media responses, compare the existing bot's health/webhook, then create and verify the short URL. Update this record with actual deployment results.
