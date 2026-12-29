// worker.js and account.js outside Cloudflare (the tests): the Durable Object is a plain in-memory store.
import { readFileSync, writeFileSync, mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { createHash, randomBytes } from "node:crypto";
import { createServer } from "node:http";

// entry: another module of the Worker, for a check of one plain function of it
export async function loadWorker(entry = "worker") {
  const dir = mkdtempSync(join(tmpdir(), "uh-meet-"));
  for (const name of ["worker", "account", "licence", "payments", "group", "camera", "limits", "backup", "box", "address"]) {
    const source = readFileSync(new URL(`./${name}.js`, import.meta.url), "utf8")
      .replace(
        'import { DurableObject } from "cloudflare:workers";',
        "class DurableObject { constructor(ctx, env) { this.ctx = ctx; this.env = env; } }",
      )
      .replace(/"\.\/(\w+)\.js"/g, '"./$1.mjs"');
    writeFileSync(join(dir, name + ".mjs"), source);
  }
  return import("file://" + join(dir, entry + ".mjs").replace(/\\/g, "/"));
}

function storage() {
  const data = new Map();
  const kept = {
    data,
    alarm: 0,
    get: async (k) => structuredClone(data.get(k)),
    put: async (k, v) => void data.set(k, structuredClone(v)),
    delete: async (k) => void (Array.isArray(k) ? k : [k]).forEach((one) => data.delete(one)),
    deleteAll: async () => data.clear(),
    list: async ({ prefix = "" } = {}) =>
      new Map([...data].filter(([k]) => k.startsWith(prefix)).sort(([a], [b]) => (a < b ? -1 : 1)).map(([k, v]) => [k, structuredClone(v)])),
    setAlarm: async (at) => void (kept.alarm = Number(at)),
  };
  return kept;
}

// As Cloudflare does it: an id is 64 hex that belongs to its namespace (another namespace gives the same name another
// id and refuses this one), and an object knows its name only when it was started by name.
export function namespace(Class, env = {}) {
  const objects = new Map();
  const space = randomBytes(8).toString("hex");
  const id = (text, name) => ({ name, toString: () => text });
  const idFromName = (name) => id(space + createHash("sha256").update(space + name).digest("hex").slice(0, 48), name);
  const get = (given) => {
    const of = typeof given === "string" ? idFromName(given) : given; // the older tests reach in by name
    const key = of.toString();
    if (!objects.has(key)) {
      const kept = storage();
      objects.set(key, { kept, name: of.name, object: new Class({ storage: kept, id: of }, env) });
    }
    return objects.get(key).object;
  };
  return {
    space,
    className: Class.name,
    idFromName,
    idFromString: (text) => {
      if (!/^[0-9a-f]{64}$/.test(text) || !text.startsWith(space)) throw new Error("not an id of this namespace");
      return id(text, undefined);
    },
    get,
    // For the tests: every alarm that is due at `at` (ms) rings, as Cloudflare would ring it. → how many rang.
    ring: async (at) => {
      let rang = 0;
      for (const o of objects.values())
        if (o.kept.alarm && o.kept.alarm <= at) {
          o.kept.alarm = 0;
          rang += 1;
          await o.object.alarm();
        }
      return rang;
    },
    // … and what an object holds now (by name).
    stored: (name) => (objects.get(idFromName(name).toString()) || { kept: { data: new Map() } }).kept.data,
    // For the tests: [name, object] of every object started by name.
    entries: () => [...objects.values()].filter((o) => o.name !== undefined).map((o) => [o.name, o.object]),
    // What Cloudflare's REST API lists (the objects themselves stay as they are).
    listed: () => [...objects].map(([key, o]) => ({ id: key, hasStoredData: o.kept.data.size > 0 })),
  };
}

// The worker's bindings, all empty: a fresh database.
export function database(mod, more = {}) {
  const env = { ...more };
  Object.assign(env, {
    WHERE: namespace(mod.Where, env),
    ACCOUNT: namespace(mod.Account, env),
    LICENCES_DB: namespace(mod.Licences, env),
    GROUPS: namespace(mod.Groups, env),
    BACKUP: namespace(mod.Backup, env),
  });
  return env;
}

// Cloudflare's two list calls (backup_repo/backup.mjs, backup_tool.mjs) over the local namespaces, or null.
export function cloudflareList(env, url) {
  const spaces = Object.values(env).filter((v) => v && typeof v.listed === "function");
  const match = url.pathname.match(/^\/client\/v4\/accounts\/[^/]+\/workers\/durable_objects\/namespaces(?:\/([^/]+)\/objects)?$/);
  if (!match) return null;
  let result;
  if (!match[1]) result = spaces.map((s) => ({ id: s.space, class: s.className, script: "uh-meet", use_sqlite: true }));
  else result = (spaces.find((s) => s.space === match[1]) || { listed: () => [] }).listed();
  return new Response(JSON.stringify({ success: true, result, result_info: { cursor: "" } }), { status: 200 });
}

// The worker over HTTP on this PC: {port, close}. `before(url)` may answer a request itself.
export async function listen(mod, env, before = async () => null) {
  const server = createServer(async (req, res) => {
    const chunks = [];
    for await (const chunk of req) chunks.push(chunk);
    const url = new URL("http://local" + req.url);
    let response = (await before(url)) || cloudflareList(env, url);
    if (!response) {
      const headers = { ...req.headers, "cf-connecting-ip": "127.0.0.1" };
      const body = req.method === "GET" || req.method === "HEAD" ? undefined : Buffer.concat(chunks);
      response = await mod.default.fetch(new Request(url, { method: req.method, headers, body }), env);
    }
    res.writeHead(response.status, { "content-type": "application/json" });
    res.end(await response.text());
  });
  await new Promise((done) => server.listen(0, "127.0.0.1", done));
  return { port: server.address().port, url: "http://127.0.0.1:" + server.address().port, close: () => server.close() };
}
