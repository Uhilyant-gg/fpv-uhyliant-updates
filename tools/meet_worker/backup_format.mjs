// The owner's key and the reading of a cloud copy (backup.js writes it). Runs on the owner's PC only: Node, no network.
//
// A copy is one JSON file: {format, version, run, key, chunks: [{ek, iv, ct}], seal: {ek, iv, ct, mac}}. Each piece has
// its own AES-256-GCM key, itself encrypted with the owner's RSA public key. The seal lists the pieces (so a cut or
// shuffled file is seen) and is signed with a secret only the Worker and the owner's key file hold (so a file made up by
// somebody with the public key is not taken). Everything is checked before anything is returned.

import {
  constants,
  createDecipheriv,
  createHash,
  createHmac,
  generateKeyPairSync,
  privateDecrypt,
  randomBytes,
  timingSafeEqual,
} from "node:crypto";

export class Refused extends Error {}

export function newKey() {
  const { publicKey, privateKey } = generateKeyPairSync("rsa", {
    modulusLength: 3072,
    publicKeyEncoding: { type: "spki", format: "der" },
    privateKeyEncoding: { type: "pkcs8", format: "pem" },
  });
  return {
    format: "uh-backup-key",
    version: 1,
    made: new Date().toISOString(),
    public: publicKey.toString("base64"),
    private: privateKey,
    mac: randomBytes(32).toString("base64"),
  };
}

export function readKey(text) {
  let key;
  try {
    key = JSON.parse(text);
  } catch {
    key = null;
  }
  if (!key || key.format !== "uh-backup-key" || key.version !== 1 || !key.public || !key.private || !key.mac)
    throw new Refused("this is not the key file of the cloud copies");
  return key;
}

// What goes into the worker secret BACKUP_KEY: never the private key.
export const workerKey = (key) => JSON.stringify({ public: key.public, mac: key.mac });
export const keyPrint = (key) => createHash("sha256").update(Buffer.from(key.public, "base64")).digest("hex").slice(0, 16);

const fields = (value, names) =>
  value !== null &&
  typeof value === "object" &&
  Object.keys(value).sort().join() === [...names].sort().join() &&
  names.every((n) => value[n] !== undefined);

function decrypt(key, piece, about) {
  const secret = privateDecrypt(
    { key: key.private, padding: constants.RSA_PKCS1_OAEP_PADDING, oaepHash: "sha256" },
    Buffer.from(piece.ek, "base64"),
  );
  const data = Buffer.from(piece.ct, "base64");
  const cipher = createDecipheriv("aes-256-gcm", secret, Buffer.from(piece.iv, "base64"));
  cipher.setAAD(Buffer.from(about));
  cipher.setAuthTag(data.subarray(-16));
  return JSON.parse(Buffer.concat([cipher.update(data.subarray(0, -16)), cipher.final()]).toString("utf8"));
}

const print = (piece) => createHash("sha256").update(piece.ek + "|" + piece.iv + "|" + piece.ct).digest("hex");

// → {run, at, counts, objects: [{ns, id, name, data}]}; Refused for anything that is not wholly a copy of this key.
export function openCopy(text, key) {
  let copy;
  try {
    copy = JSON.parse(text);
  } catch {
    throw new Refused("the file is cut short or is not a copy");
  }
  if (!copy || copy.format !== "uh-backup" || copy.version !== 1) throw new Refused("not a copy, or a format this tool does not know");
  if (!fields(copy, ["format", "version", "run", "key", "chunks", "seal"]) || !Array.isArray(copy.chunks))
    throw new Refused("the file was changed");
  if (copy.key !== keyPrint(key)) throw new Refused("this copy was made for another key");
  const about = (n) => `uh-backup|1|${copy.run}|${n}`;
  const { seal } = copy;
  if (!fields(seal, ["ek", "iv", "ct", "mac"])) throw new Refused("the file was changed");
  const signed = about("seal") + "|" + seal.ek + "|" + seal.iv + "|" + seal.ct;
  const mac = Buffer.from(createHmac("sha256", Buffer.from(key.mac, "base64")).update(signed).digest("hex"));
  const given = Buffer.from(String(seal.mac));
  if (given.length !== mac.length || !timingSafeEqual(given, mac))
    throw new Refused("the file was changed, or was not made by the cloud with this key");
  try {
    const end = decrypt(key, seal, about("seal"));
    if (end.run !== copy.run || end.chunks.length !== copy.chunks.length) throw new Refused("pieces are missing");
    const objects = [];
    copy.chunks.forEach((piece, n) => {
      if (!fields(piece, ["ek", "iv", "ct"]) || print(piece) !== end.chunks[n]) throw new Refused("a piece was changed");
      const inside = decrypt(key, piece, about(n));
      if (inside.run !== copy.run || inside.n !== n) throw new Refused("a piece is out of place");
      objects.push(...inside.objects);
    });
    if (objects.length !== (end.counts.objects || 0)) throw new Refused("records are missing");
    return { run: copy.run, at: end.at, counts: end.counts, objects };
  } catch (error) {
    if (error instanceof Refused) throw error;
    throw new Refused("the copy cannot be decrypted: damaged, or another key");
  }
}
