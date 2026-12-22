// The worker over HTTP on this PC, without Cloudflare and Brevo, for the station's tests: everything is in memory,
// the letters are kept and shown at GET /__mail. Prints its port on the first line.
//   node serve_local.mjs [--no-mail] [--emails=a@b.com,…] [--licences] [--developers=a@b.com,…]
import { createServer } from "node:http";
import { loadWorker, namespace } from "./load_worker.mjs";

const mod = await loadWorker();
const flags = process.argv.slice(2);
const env = {
  WHERE: namespace(mod.Where),
  ACCOUNT: namespace(mod.Account),
  LICENCES_DB: namespace(mod.Licences),
  GROUPS: namespace(mod.Groups),
};
if (!flags.includes("--no-mail")) Object.assign(env, { BREVO_API_KEY: "test", MAIL_FROM: "station@example.com" });
const emails = flags.find((f) => f.startsWith("--emails="));
if (emails) env.ACCOUNT_EMAILS = emails.slice("--emails=".length);
if (flags.includes("--licences")) env.LICENCES = "on";
const developers = flags.find((f) => f.startsWith("--developers="));
if (developers) env.DEVELOPER_EMAILS = developers.slice("--developers=".length);

const mail = [];
globalThis.fetch = async (url, init) => {
  if (!String(url).startsWith("https://api.brevo.com/")) throw new Error("no network in the local worker");
  const body = JSON.parse(init.body);
  mail.push({ to: body.to[0].email, text: body.textContent });
  return new Response("{}", { status: 201 });
};

const server = createServer(async (req, res) => {
  const chunks = [];
  for await (const chunk of req) chunks.push(chunk);
  let response;
  if (req.url === "/__mail") response = new Response(JSON.stringify(mail));
  else {
    const headers = { ...req.headers, "cf-connecting-ip": "127.0.0.1" };
    const body = req.method === "GET" || req.method === "HEAD" ? undefined : Buffer.concat(chunks);
    response = await mod.default.fetch(new Request("http://local" + req.url, { method: req.method, headers, body }), env);
  }
  res.writeHead(response.status, { "content-type": "application/json" });
  res.end(await response.text());
});
server.listen(0, "127.0.0.1", () => console.log(server.address().port));
// The test that started it closed its end: the worker stops.
process.stdin.resume();
process.stdin.on("end", () => process.exit(0));
