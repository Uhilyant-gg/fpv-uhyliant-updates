// Cloudflare Worker entry: HTTP transport around the pure protocol module.
// Never logs request bodies, passwords or tokens.

import { createApp } from './accounts.mjs';
import { createStore } from './d1_store.mjs';
import { createMailer } from './mail.mjs';

const BODY_LIMIT_BYTES = 128 * 1024;
const encoder = new TextEncoder();

function json(status, payload) {
  return new Response(JSON.stringify(payload), {
    status,
    headers: {
      'content-type': 'application/json; charset=utf-8',
      'cache-control': 'no-store',
    },
  });
}

async function readJsonBody(request) {
  if (request.method === 'GET' || request.method === 'HEAD') return { body: null };
  const declared = Number(request.headers.get('content-length') || '0');
  if (Number.isFinite(declared) && declared > BODY_LIMIT_BYTES) {
    return { failure: json(413, { error: 'payload-too-large' }) };
  }
  const text = await request.text();
  if (encoder.encode(text).length > BODY_LIMIT_BYTES) {
    return { failure: json(413, { error: 'payload-too-large' }) };
  }
  if (!text.trim()) return { body: null };
  try {
    return { body: JSON.parse(text) };
  } catch {
    return { failure: json(400, { error: 'bad-request' }) };
  }
}

export default {
  async fetch(request, env, ctx) {
    const url = new URL(request.url);
    const parsed = await readJsonBody(request);
    if (parsed.failure) return parsed.failure;
    try {
      const app = createApp({
        store: createStore(env.DB),
        mailer: createMailer({
          apiKey: env.BREVO_API_KEY,
          sender: env.BREVO_SENDER,
          senderName: env.BREVO_SENDER_NAME,
        }),
        now: () => Date.now(),
      });
      const result = await app.handle({
        method: request.method,
        path: url.pathname,
        headers: Object.fromEntries(request.headers),
        body: parsed.body,
      });
      return json(result.status, result.json);
    } catch {
      // A configuration or binding failure; details stay in the Cloudflare logs.
      console.error('[cloud] request failed');
      return json(500, { error: 'server-error' });
    }
  },
};
