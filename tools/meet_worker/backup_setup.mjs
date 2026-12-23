// One command that switches the daily copy of the cloud on (README_UA.md «Резервна копія хмари»). Run by the OWNER, on
// his PC, from tools/meet_worker, with `gh` signed in:  node backup_setup.mjs
// It makes the key file (kept by the owner), the private repository of the copies with its schedule and secrets, and
// the two worker secrets. Running it again keeps the key and renews the rest.

import { randomBytes } from "node:crypto";
import { copyFileSync, existsSync, mkdirSync, mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { homedir, tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
import { keyPrint, newKey, readKey, workerKey } from "./backup_format.mjs";
import { ask, run } from "./backup_shell.mjs";

const HERE = dirname(fileURLToPath(import.meta.url));
export const SOURCE = "Uhilyant-gg/fpv-uhyliant-updates";
export const COPIES = "Uhilyant-gg/fpv-uhyliant-cloud-copies";
const KEY_FILE = join(homedir(), "Documents", "uhyliant-cloud-copy-key.json");

// `tools`: run(command, args, options), ask(question, hidden), checkToken({token, account}), log.
export async function setup(tools, { keyFile = KEY_FILE, repo = COPIES, work = mkdtempSync(join(tmpdir(), "copies-")) } = {}) {
  const { run, ask, log } = tools;
  if (repo.toLowerCase() === SOURCE.toLowerCase()) throw new Error("never the public repository");
  run("gh", ["auth", "status"], { quiet: true });

  log("1. Ключ Cloudflare лише для читання (Cloudflare → My Profile → API Tokens → Create Token → Create Custom Token:\n" +
    "   Account · Workers Scripts · Read) та Account ID (Workers & Pages, праворуч).");
  const token = await ask("   Вставте ключ (його не видно): ", true);
  const account = await ask("   Вставте Account ID: ");
  if (!token || !/^[0-9a-f]{32}$/.test(account)) throw new Error("ключ порожній або Account ID не 32 знаки");
  await tools.checkToken({ token, account });

  let key;
  if (existsSync(keyFile)) key = readKey(readFileSync(keyFile, "utf8"));
  else {
    key = newKey();
    mkdirSync(dirname(keyFile), { recursive: true });
    writeFileSync(keyFile, JSON.stringify(key, null, 1), { mode: 0o600, flag: "wx" });
  }
  log(`2. Ваш ключ від копій: ${keyFile} (відбиток ${keyPrint(key)}).`);

  const url = run("gh", ["variable", "get", "MEET_URL", "--repo", SOURCE], { quiet: true }).trim();

  log(`3. Приватний репозиторій ${repo}.`);
  try {
    run("gh", ["repo", "view", repo, "--json", "isPrivate"], { quiet: true });
  } catch {
    run("gh", ["repo", "create", repo, "--private", "--add-readme", "--description", "Encrypted copies of the FPV Uhyliant cloud"]);
  }
  if (JSON.parse(run("gh", ["repo", "view", repo, "--json", "isPrivate"], { quiet: true })).isPrivate !== true)
    throw new Error(`${repo} не приватний: зупинено`);

  const clone = join(work, "repo");
  run("gh", ["repo", "clone", repo, clone], { quiet: true });
  mkdirSync(join(clone, ".github", "workflows"), { recursive: true });
  copyFileSync(join(HERE, "backup_repo", "backup.mjs"), join(clone, "backup.mjs"));
  copyFileSync(join(HERE, "backup_repo", "backup.yml"), join(clone, ".github", "workflows", "backup.yml"));
  run("git", ["add", "backup.mjs", ".github/workflows/backup.yml"], { cwd: clone, quiet: true });
  if (run("git", ["status", "--porcelain"], { cwd: clone, quiet: true }).trim()) {
    run("git", ["commit", "-m", "The daily copy of the cloud"], { cwd: clone, quiet: true });
    run("git", ["push"], { cwd: clone, quiet: true });
  }

  const shared = randomBytes(32).toString("hex");
  log("4. Секрети приватного репозиторію.");
  for (const [name, value] of [["CLOUDFLARE_API_TOKEN", token], ["CLOUDFLARE_ACCOUNT_ID", account], ["BACKUP_TOKEN", shared]])
    run("gh", ["secret", "set", name, "--repo", repo], { input: value, quiet: true });
  for (const [name, value] of [["MEET_URL", url], ["KEY_PRINT", keyPrint(key)]])
    run("gh", ["variable", "set", name, "--repo", repo, "--body", value], { quiet: true });

  log("5. Секрети довідника (перший раз відкриється вхід Cloudflare).");
  for (const [name, value] of [["BACKUP_KEY", workerKey(key)], ["BACKUP_TOKEN", shared]])
    run("npx", ["--yes", "wrangler@4", "secret", "put", name], { cwd: HERE, input: value });

  run("gh", ["workflow", "run", "backup.yml", "--repo", repo], { quiet: true });
  log(`\nГотово. Перша копія вже запущена: https://github.com/${repo}/actions\n` +
    "Якщо вона червона з «OFF at the worker» — довідник ще старий, запрацює після наступного випуску станції.\n" +
    `ЗАРАЗ скопіюйте ${keyFile} на флешку і в менеджер паролів: без нього копії не прочитати.`);
}

async function checkToken({ token, account }) {
  const response = await fetch(`https://api.cloudflare.com/client/v4/accounts/${account}/workers/durable_objects/namespaces?per_page=1000`, {
    headers: { authorization: "Bearer " + token },
  });
  if (!response.ok) throw new Error(`Cloudflare не прийняв ключ (${response.status})`);
  if (!(await response.json()).result.some((s) => s.script === "uh-meet")) throw new Error("у цьому акаунті немає uh-meet");
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  try {
    await setup({ run, ask, checkToken, log: console.log });
  } catch (error) {
    console.error("Не вдалося: " + error.message);
    process.exitCode = 1;
  }
}
