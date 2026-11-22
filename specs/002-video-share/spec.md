# Free video link

The owner requested a public link to the supplied 91-second video, completely free hosting, a very short URL, and compression without a large quality reduction. This is a separate static site on the existing Cloudflare Free account.

Acceptance scenarios:

- V1: Opening the link shows only a responsive video player, without login, advertising, analytics, or a QR code.
- V2: The compressed H.264/AAC MP4 remains at the original resolution if practical, is smaller than 25 MiB, and is visually checked against the original.
- V3: Full playback, byte-range requests, seeking, HEAD, and unavailable paths behave correctly. Range handling must support browsers that require it, including Safari.
- V4: No R2 subscription, paid plan, custom domain purchase, or recurring charge is introduced. The bot deployment, data, and webhook remain unchanged.
- V5: A free shortener redirects a short URL to the public player. The underlying Cloudflare URL remains available if that third-party redirect stops working.

The video is intentionally public to anyone with its URL and persists until the owner replaces it or removes this deployment. Original and compressed media remain outside Git. There is no application database, visitor tracking, receipt store, or cleanup job.
