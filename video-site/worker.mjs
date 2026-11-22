// Static assets handle the page; only video requests need this range adapter.
function selectedBytes(body, start, end) {
  const reader = body.getReader();
  let offset = 0;
  return new ReadableStream({
    async pull(controller) {
      try {
        while (true) {
          const { value, done } = await reader.read();
          if (done) { controller.close(); return; }
          const chunkStart = offset;
          offset += value.byteLength;
          if (offset <= start) continue;
          controller.enqueue(value.subarray(Math.max(0, start - chunkStart), Math.min(value.length, end + 1 - chunkStart)));
          if (offset > end) {
            controller.close();
            await reader.cancel();
          }
          return;
        }
      } catch (error) { controller.error(error); }
    },
    cancel(reason) { return reader.cancel(reason); },
  });
}

export default {
  async fetch(request, env) {
    if (!['GET', 'HEAD'].includes(request.method)) {
      return new Response(null, { status: 405, headers: { Allow: 'GET, HEAD' } });
    }
    const range = request.headers.get('Range');
    const ifRange = request.headers.get('If-Range');
    const assetRequest = new Request(request, { headers: new Headers(request.headers) });
    assetRequest.headers.delete('Range');
    const response = await env.ASSETS.fetch(assetRequest);
    if (response.status !== 200 || new URL(request.url).pathname !== '/video.mp4') return response;
    const headers = new Headers(response.headers);
    headers.set('Accept-Ranges', 'bytes');
    // ASSETS.fetch can omit Content-Length inside workerd, even though the
    // external response has it. Deployment supplies the exact asset size.
    const size = Number(headers.get('Content-Length') ?? env.VIDEO_BYTES);
    if (Number.isSafeInteger(size) && size > 0) headers.set('Content-Length', String(size));
    const fullResponse = () => new Response(response.body, { status: 200, headers });
    if (request.method === 'HEAD') return fullResponse();
    if (ifRange && (ifRange.startsWith('W/') ||
      ![headers.get('ETag'), headers.get('Last-Modified')].includes(ifRange))) return fullResponse();
    const match = /^bytes=(\d*)-(\d*)$/.exec(range || '');
    if (!match || (!match[1] && !match[2])) return fullResponse();
    if (!Number.isSafeInteger(size) || size <= 0) return fullResponse();
    const start = match[1] ? Number(match[1]) : Math.max(0, size - Number(match[2]));
    const end = match[1] ? (match[2] ? Math.min(Number(match[2]), size - 1) : size - 1) : size - 1;
    if (!Number.isSafeInteger(start) || !Number.isSafeInteger(end) ||
      start >= size || start > end || (!match[1] && Number(match[2]) === 0)) {
      if (response.body) await response.body.cancel();
      headers.set('Content-Range', `bytes */${size}`);
      headers.set('Content-Length', '0');
      return new Response(null, { status: 416, headers });
    }
    headers.set('Content-Range', `bytes ${start}-${end}/${size}`);
    headers.set('Content-Length', String(end - start + 1));
    return new Response(selectedBytes(response.body, start, end), { status: 206, headers });
  },
};
