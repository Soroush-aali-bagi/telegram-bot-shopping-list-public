import test from 'node:test';
import assert from 'node:assert/strict';
import worker from './worker.mjs';

const data = Uint8Array.from({ length: 200000 }, (_, i) => i % 251);
function environment() {
  return { ASSETS: { async fetch(request) {
    assert.equal(request.headers.get('range'), null);
    if (new URL(request.url).pathname !== '/video.mp4') {
      return new Response('Not found', { status: 404 });
    }
    return new Response(request.method === 'HEAD' ? null : data, {
      headers: { 'Content-Length': String(data.length), 'Content-Type': 'video/mp4', ETag: '"video-1"' },
    });
  } } };
}
function fetchVideo(headers = {}, method = 'GET', path = '/video.mp4') {
  return worker.fetch(new Request(`https://video.example${path}`, { headers, method }), environment());
}

test('full video streams unchanged with range support', async () => {
  const response = await fetchVideo();
  assert.equal(response.status, 200);
  assert.equal(response.headers.get('accept-ranges'), 'bytes');
  assert.deepEqual(new Uint8Array(await response.arrayBuffer()), data);
});

for (const [range, start, end] of [
  ['bytes=0-1', 0, 1],
  ['bytes=65400-131200', 65400, 131200],
  ['bytes=190000-', 190000, 199999],
  ['bytes=-1234', 198766, 199999],
  ['bytes=199990-999999', 199990, 199999],
  ['bytes=-999999', 0, 199999],
]) {
  test(`range ${range} returns the exact bytes`, async () => {
    const response = await fetchVideo({ Range: range });
    assert.equal(response.status, 206);
    assert.equal(response.headers.get('content-range'), `bytes ${start}-${end}/${data.length}`);
    assert.equal(response.headers.get('content-length'), String(end - start + 1));
    assert.deepEqual(new Uint8Array(await response.arrayBuffer()), data.slice(start, end + 1));
  });
}

for (const range of ['bytes=200000-', 'bytes=50-1', 'bytes=-0', 'bytes=90071992547409920-']) {
  test(`unsatisfiable range ${range} returns 416`, async () => {
    const response = await fetchVideo({ Range: range });
    assert.equal(response.status, 416);
    assert.equal(response.headers.get('content-range'), `bytes */${data.length}`);
    assert.equal(await response.text(), '');
  });
}

test('unsupported and malformed ranges fall back to full response', async () => {
  for (const range of ['bytes=0-1,4-5', 'items=0-1', 'bytes=hello']) {
    assert.equal((await fetchVideo({ Range: range })).status, 200);
  }
});

test('HEAD ignores ranges and returns metadata without a body', async () => {
  const response = await fetchVideo({ Range: 'bytes=0-1' }, 'HEAD');
  assert.equal(response.status, 200);
  assert.equal(response.headers.get('content-length'), String(data.length));
  assert.equal(await response.text(), '');
});

test('runtime asset responses without Content-Length use deployed file size', async () => {
  const env = { VIDEO_BYTES: String(data.length), ASSETS: { async fetch() {
    return new Response(data, { headers: { 'Content-Type': 'video/mp4' } });
  } } };
  const response = await worker.fetch(new Request('https://video.example/video.mp4', {
    headers: { Range: 'bytes=65400-131200' },
  }), env);
  assert.equal(response.status, 206);
  assert.equal(response.headers.get('content-range'), `bytes 65400-131200/${data.length}`);
  assert.deepEqual(new Uint8Array(await response.arrayBuffer()), data.slice(65400, 131201));
});

test('If-Range mismatch returns full response; matching ETag returns range', async () => {
  assert.equal((await fetchVideo({ Range: 'bytes=0-1', 'If-Range': '"old"' })).status, 200);
  assert.equal((await fetchVideo({ Range: 'bytes=0-1', 'If-Range': '"video-1"' })).status, 206);
});

test('missing assets stay 404 and mutations are rejected', async () => {
  assert.equal((await fetchVideo({}, 'GET', '/missing')).status, 404);
  const response = await fetchVideo({}, 'POST');
  assert.equal(response.status, 405);
  assert.equal(response.headers.get('allow'), 'GET, HEAD');
});

test('cancelling a selected range cancels the upstream stream', async () => {
  let cancelled = false;
  const env = { ASSETS: { async fetch() {
    return new Response(new ReadableStream({
      pull(controller) { controller.enqueue(new Uint8Array(1024)); },
      cancel() { cancelled = true; },
    }), { headers: { 'Content-Length': '200000' } });
  } } };
  const response = await worker.fetch(new Request('https://video.example/video.mp4', {
    headers: { Range: 'bytes=1000-1001' },
  }), env);
  assert.equal((await response.arrayBuffer()).byteLength, 2);
  assert.equal(cancelled, true);
});
