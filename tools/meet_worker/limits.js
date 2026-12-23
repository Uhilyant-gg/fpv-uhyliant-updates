// What a limit counts by, and how much of a request is read (every file of the worker uses these).

// The caller's network: an IPv4 address, or the /64 of an IPv6 one (one home or phone has a whole /64, so counting its
// single addresses counts nothing).
export function network(ip) {
  const text = String(ip || "").toLowerCase().split("%")[0];
  if (!text.includes(":")) return text;
  const mapped = text.match(/^::ffff:(\d+\.\d+\.\d+\.\d+)$/);
  if (mapped) return mapped[1];
  const [head, tail] = text.split("::");
  const left = head ? head.split(":") : [];
  const right = tail ? tail.split(":") : [];
  const zeros = tail === undefined ? [] : Array(Math.max(0, 8 - left.length - right.length)).fill("0");
  return [...left, ...zeros, ...right].slice(0, 4).map((part) => part.replace(/^0+(?=.)/, "")).join(":") + "::/64";
}

// The request's text, null when it is over `max` bytes: known from its stated length, else while it is read.
export async function readText(request, max) {
  if (Number(request.headers.get("content-length") || 0) > max) return null;
  if (!request.body) return "";
  const reader = request.body.getReader();
  const decoder = new TextDecoder();
  let size = 0;
  let text = "";
  for (;;) {
    const { done, value } = await reader.read();
    if (done) return text + decoder.decode();
    size += value.byteLength;
    if (size > max) {
      await reader.cancel();
      return null;
    }
    text += decoder.decode(value, { stream: true });
  }
}

// Reads a minute per network, kept in this running copy of the worker only (a stored count would cost a write for every
// read). Room for a whole group behind one address: the stations look every second for a camera that fell silent.
const READS_PER_MINUTE = 1200;
const reads = { minute: 0, by: new Map() };
export function readsTooOften(net) {
  const minute = Math.floor(Date.now() / 60000);
  if (reads.minute !== minute) {
    reads.minute = minute;
    reads.by.clear();
  }
  const count = (reads.by.get(net) || 0) + 1;
  reads.by.set(net, count);
  return count > READS_PER_MINUTE;
}
