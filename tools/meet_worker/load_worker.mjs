// worker.js and account.js outside Cloudflare (the tests): the Durable Object is a plain in-memory store.
import { readFileSync, writeFileSync, mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

export async function loadWorker() {
  const dir = mkdtempSync(join(tmpdir(), "uh-meet-"));
  for (const name of ["worker", "account", "licence", "payments", "group", "camera", "limits"]) {
    const source = readFileSync(new URL(`./${name}.js`, import.meta.url), "utf8")
      .replace(
        'import { DurableObject } from "cloudflare:workers";',
        "class DurableObject { constructor(ctx, env) { this.ctx = ctx; this.env = env; } }",
      )
      .replace(/"\.\/(\w+)\.js"/g, '"./$1.mjs"');
    writeFileSync(join(dir, name + ".mjs"), source);
  }
  return import("file://" + join(dir, "worker.mjs").replace(/\\/g, "/"));
}

function storage() {
  const data = new Map();
  return {
    get: async (k) => structuredClone(data.get(k)),
    put: async (k, v) => void data.set(k, structuredClone(v)),
    delete: async (k) => void data.delete(k),
    deleteAll: async () => data.clear(),
    setAlarm: async () => {},
  };
}

export function namespace(Class) {
  const objects = new Map();
  return {
    idFromName: (name) => name,
    get: (name) => {
      if (!objects.has(name)) objects.set(name, new Class({ storage: storage() }, {}));
      return objects.get(name);
    },
  };
}
