// The worker over HTTP on this PC, without Cloudflare and Brevo, for the station's tests: everything is in memory,
// the letters are kept and shown at GET /__mail. Prints its port on the first line.
//   node serve_local.mjs [--no-mail] [--emails=a@b.com,…] [--licences] [--developers=a@b.com,…]
import { database, listen, loadWorker } from "./load_worker.mjs";

const mod = await loadWorker();
const flags = process.argv.slice(2);
const env = database(mod);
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

// GET /__later?s=700: the worker's clock goes that many seconds on (a session grows old without the test waiting).
const realNow = Date.now;
let ahead = 0;
Date.now = () => realNow() + ahead;
const { port } = await listen(mod, env, async (url) => {
  if (url.pathname === "/__later") ahead += 1000 * Number(url.searchParams.get("s") || 0);
  if (url.pathname === "/__later") return new Response("{}");
  return url.pathname === "/__mail" ? new Response(JSON.stringify(mail)) : null;
});
console.log(port);
// The test that started it closed its end: the worker stops.
process.stdin.resume();
process.stdin.on("end", () => process.exit(0));
