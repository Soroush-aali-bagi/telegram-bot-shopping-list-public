# Verification

Local preparation, publication, and short-link creation completed 2026-11-22 after the owner completed Cloudflare reauthentication. Public addresses and the deployed version identifier are retained in the ignored local receipt `.cache/video-share/deployment.json`.

- Source: 62,559,504 bytes, approximately 91 seconds, 1280 × 960, 30 fps, H.264/AAC.
- Encoded: 23,095,731 bytes (22.03 MiB), approximately 63% smaller, same resolution and frame rate, H.264 CRF 23 / slow preset, AAC 112 kbps, fast-start MP4, source metadata removed.
- The full video decoded successfully during an SSIM comparison against the source. Overall SSIM: 0.950242. A corresponding frame at 35 seconds was visually compared and remains close to the source, with some detail softened by compression. This is lossy encoding, not a guarantee of identical quality.
- 66 existing Python unit tests passed; after adding deployment guards, all 19 deployment tests passed, including the two new tests. The bot handlers and D1 bindings were not changed.
- All 17 Node regression tests passed, covering exact range contents, chunk boundaries, suffix and open ranges, clamping, unsatisfiable ranges, HEAD, If-Range, missing paths, methods, upstream cancellation, and asset responses with no Content-Length.
- The independent Worker dry-run build passed. Its only bindings are static assets and the nonsecret exact video byte count.
- Actual local workerd checks passed for the player page, Safari's initial two-byte probe, a late-file seek at byte 22,000,000, and HEAD metadata/body behavior. These are HTTP/runtime checks, not a Safari device test.
- The local runtime test caught that internal `ASSETS.fetch` responses can omit Content-Length, despite the external response having it. Deployment now supplies `VIDEO_BYTES`; this behavior is covered by a regression test.
- The independent `v` Worker deployed successfully using `scripts/deploy.py --video-site`, with static assets and the exact media byte count as its only bindings. No paid plan or R2 subscription was enabled.
- Live HTTP checks passed for the player (200 with video markup and noindex headers), JPEG poster, MP4 HEAD (200, correct content type and 23,095,731-byte length), initial range `bytes=0-1`, late seek `bytes=22000000-22000999`, and suffix range `bytes=-1024`. Every range returned 206, correct Content-Range, and bytes matching the local compressed file. A seek starting at EOF returned 416 and the correct total length.
- After video publication, the existing bot's health endpoint returned 200 with `ok: true`. Its registered webhook URL, maximum connections, and allowed updates matched the private pre-deployment baseline. No bot activation, migration, webhook change, or R2 setup was invoked. No real user's Telegram conversation was exercised.
- The is.gd short URL was created through the documented free API without optional detailed statistics, then followed successfully to the deployed player with video markup. Both direct and short addresses are in the ignored deployment receipt; personal media and links were not committed.
- Browser verification was attempted but the computer-use tool stopped because URL policy enforcement is unsupported for the available Windows browser. No browser playback success is claimed.

Future updates use `python scripts/deploy.py --video-site`. Preserve the short URL's destination, verify the player and media after replacement, and retain the original privately. Browser/device playback remains the verification limitation described above.
