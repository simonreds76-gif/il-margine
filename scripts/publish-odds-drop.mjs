import { readFile } from "node:fs/promises";
import { join } from "node:path";
import { createClient } from "@supabase/supabase-js";
import { bucket, publish } from "../src/lib/odds-drop-store.mjs";

try {
  const url = process.env.NEXT_PUBLIC_SUPABASE_URL;
  const secret = process.env.SUPABASE_SERVICE_ROLE_KEY;
  if (!secret || !/^https:\/\/[a-z0-9]+\.supabase\.co\/?$/.test(url ?? "")) throw Error();
  const { storage } = createClient(url, secret, {
    auth: { persistSession: false, autoRefreshToken: false },
    global: { fetch: (url, init) => fetch(url, { ...init, redirect: "error", signal: AbortSignal.timeout(15000) }) },
  });
  const [directory, mode] = process.argv.slice(2);
  if (mode === "--init-private-bucket") {
    const info = await storage.getBucket(bucket);
    if (String(info.error?.statusCode) === "404") {
      const created = await storage.createBucket(bucket, { public: false });
      if (created.error) throw Error();
    }
  }
  const snapshots = {};
  for (const sport of ["football", "basketball"]) {
    snapshots[sport] = JSON.parse(await readFile(join(directory, sport + ".json"), "utf8"));
  }
  await publish(storage, secret, snapshots);
  console.log("Private snapshot verified");
} catch {
  console.error("Private snapshot delivery failed. Check server credentials, bucket privacy and local exports.");
  process.exitCode = 1;
}
