// The tunnel address of a station or a camera on the direct path (plan «прямі тунелі», section 3). THE ONE RULE is
// written out in src/app/direct_address.py; this is the same rule for the Worker, kept in step by the shared vectors
// address_vectors.json (test_address_worker.mjs and src/app/test_direct_address.py both read that file).
//   digest = sha256("uh-addr\n" + key + "\n" + c), c = 0, 1, 2…; bits = its first 19 bits
//   station = 10.64.0.0 + bits, camera = 10.72.0.0 + bits; 10.64.0.0 and 10.79.255.255 are skipped.

const BASE = { station: (10 << 24) | (64 << 16), camera: (10 << 24) | (72 << 16) };
const KEY = /^[A-Za-z0-9+/]{43}=$/;
export const MAX_N = 64;
const RESERVED = new Set([BASE.station, BASE.camera + 0x7ffff]);

async function candidate(key, kind, counter) {
  const digest = new Uint8Array(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(`uh-addr\n${key}\n${counter}`)));
  return BASE[kind] + (((digest[0] << 16) | (digest[1] << 8) | digest[2]) >> 5);
}

const text = (value) => [value >>> 24, (value >>> 16) & 255, (value >>> 8) & 255, value & 255].join(".");

// The n-th tunnel address of this key; "" for a bad key, kind or n.
export async function address(key, kind, n = 0) {
  if (!Object.hasOwn(BASE, kind) || !KEY.test(String(key)) || !Number.isInteger(n) || n < 0 || n > MAX_N) return "";
  for (let counter = 0, left = n; ; counter += 1) {
    const value = await candidate(key, kind, counter);
    if (RESERVED.has(value)) continue;
    if (left === 0) return text(value);
    left -= 1;
  }
}

// The first address of this key that nobody in `taken` has: {address, n}, or {address: "", n: -1}.
export async function firstFree(key, kind, taken) {
  const used = new Set([...taken].map(String));
  for (let n = 0; n <= MAX_N; n += 1) {
    const found = await address(key, kind, n);
    if (found && !used.has(found)) return { address: found, n };
  }
  return { address: "", n: -1 };
}
