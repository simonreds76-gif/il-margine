// Node only. One object makes a partial two-sport refresh impossible.
import { createCipheriv, createDecipheriv, hkdfSync, randomBytes } from "node:crypto";
import { gzipSync, gunzipSync } from "node:zlib";

export const bucket = "odds-drop-private";
const object = "desk-v1.bin";
const sports = ["football", "basketball"];

function key(secret) {
  if (!secret) throw Error("Missing server configuration");
  return hkdfSync("sha256", secret, bucket, object, 32);
}

function validate(pair) {
  for (const sport of sports) {
    const item = pair?.[sport];
    if (item?.sport !== sport || !Number.isFinite(item.run?.poll) || !item.health ||
        !Array.isArray(item.moves) || item.moves.some((move) => move.sport !== sport)) {
      throw Error("Invalid sport snapshot");
    }
  }
  if (pair.football.run.poll !== pair.basketball.run.poll) throw Error("Mixed polls");
}

async function privateStore(storage) {
  const info = await storage.getBucket(bucket);
  if (info.error || info.data?.public !== false) throw Error("Private bucket required");
  return storage.from(bucket);
}

async function readPair(storage, secret) {
  const store = await privateStore(storage);
  const result = await store.download(object);
  if (result.error || !result.data) throw Error("Snapshot unavailable");
  const payload = Buffer.from(await result.data.arrayBuffer());
  const cipher = createDecipheriv("aes-256-gcm", key(secret), payload.subarray(0, 12));
  cipher.setAuthTag(payload.subarray(12, 28));
  const plain = Buffer.concat([cipher.update(payload.subarray(28)), cipher.final()]);
  const pair = JSON.parse(gunzipSync(plain, { maxOutputLength: 64 * 1024 * 1024 }).toString("utf8"));
  validate(pair);
  return pair;
}

// Both sports from one read of the file.
export const loadPair = readPair;

// A label of the stored file that changes with every upload, without
// downloading it. Null when storage does not say. From the file list: the
// single file call (info) answers "not found" for files that are there.
export async function fileMark(storage) {
  const { data, error } = await storage.from(bucket).list("", { search: object, limit: 10 });
  const file = error ? null : data?.find((entry) => entry.name === object);
  const parts = [file?.updated_at, file?.metadata?.eTag, file?.metadata?.lastModified].filter(Boolean);
  return parts.length ? parts.join("|") : null;
}

export async function loadSport(storage, secret, sport) {
  if (!sports.includes(sport)) throw Error("Invalid sport");
  const pair = await readPair(storage, secret);
  return pair[sport];
}

// The lab's paper record: every Bet with what became of it. Sealed like the
// desk file but under its own name, so neither key opens the other file.
async function loadOwn(storage, secret, name) {
  if (!secret) throw Error("Missing server configuration");
  const store = await privateStore(storage);
  const result = await store.download(name);
  if (result.error || !result.data) return null; // not written yet
  const payload = Buffer.from(await result.data.arrayBuffer());
  const cipher = createDecipheriv(
    "aes-256-gcm", hkdfSync("sha256", secret, bucket, name, 32), payload.subarray(0, 12),
  );
  cipher.setAuthTag(payload.subarray(12, 28));
  const plain = Buffer.concat([cipher.update(payload.subarray(28)), cipher.final()]);
  return JSON.parse(gunzipSync(plain, { maxOutputLength: 8 * 1024 * 1024 }).toString("utf8"));
}

export async function loadRecord(storage, secret) {
  const record = await loadOwn(storage, secret, "paper-record-v1.bin");
  if (!record) return null;
  if (typeof record?.rule !== "string" || !Array.isArray(record.bets) || !record.totals) {
    throw Error("Invalid paper record");
  }
  return record;
}

// Corners and cards, written by the 15-minute football book price job.
export async function loadSide(storage, secret) {
  const side = await loadOwn(storage, secret, "side-markets-v1.bin");
  if (side && (side.schema !== 1 || !Number.isFinite(side.written) || !Array.isArray(side.rows))) {
    throw Error("Invalid corners and cards file");
  }
  return side;
}

export async function publish(storage, secret, pair) {
  validate(pair);
  const store = await privateStore(storage);
  const json = JSON.stringify({ football: pair.football, basketball: pair.basketball });
  if (Buffer.byteLength(json) > 64 * 1024 * 1024) throw Error("Snapshot too large");
  const iv = randomBytes(12);
  const cipher = createCipheriv("aes-256-gcm", key(secret), iv);
  const ciphertext = Buffer.concat([cipher.update(gzipSync(json)), cipher.final()]);
  const payload = Buffer.concat([iv, cipher.getAuthTag(), ciphertext]);
  const result = await store.upload(object, payload, {
    contentType: "application/octet-stream", upsert: true, cacheControl: "0",
  });
  if (result.error) throw Error("Snapshot upload failed");
  if (JSON.stringify(await readPair(storage, secret)) !== json) throw Error("Snapshot readback mismatch");
}
