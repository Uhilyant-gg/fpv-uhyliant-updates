// Commands and questions for the owner's scripts (backup_tool.mjs, backup_setup.mjs). A secret goes in through a
// command's input, never on its command line.

import { spawnSync } from "node:child_process";
import { createInterface } from "node:readline";
import { Writable } from "node:stream";

export function run(command, args, { cwd, input = "", quiet = false } = {}) {
  // On Windows npx is a .cmd file, which only a shell starts; no argument of ours needs quoting.
  const shell = process.platform === "win32" && command === "npx";
  const done = shell
    ? spawnSync([command, ...args].join(" "), { cwd, input, shell, encoding: "utf8" })
    : spawnSync(command, args, { cwd, input, encoding: "utf8" });
  if (done.status !== 0) {
    const why = done.error ? done.error.message : (done.stderr || "").trim().split("\n").slice(-3).join(" ");
    throw new Error(`${command} ${args.slice(0, 3).join(" ")}: ${why}`);
  }
  if (!quiet && done.stderr) process.stderr.write(done.stderr);
  return done.stdout;
}

export function ask(question, hidden = false) {
  let muted = false;
  const output = new Writable({
    write(chunk, _encoding, done) {
      if (!muted) process.stdout.write(chunk);
      done();
    },
  });
  const line = createInterface({ input: process.stdin, output, terminal: Boolean(process.stdin.isTTY) });
  return new Promise((resolve) => {
    line.question(question, (answer) => {
      line.close();
      if (hidden) process.stdout.write("\n");
      resolve(answer.trim());
    });
    muted = hidden;
  });
}
