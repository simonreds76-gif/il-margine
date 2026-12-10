import path from "node:path";
import { pathToFileURL } from "node:url";

const root = path.resolve(process.argv[2]);
const checker = pathToFileURL(path.join(root, "scripts", "compress-matchup-output.mjs"));
const { compressMatchupOutput } = await import(checker.href);
let size;
let limit;
try {
  const result = compressMatchupOutput(root, { write: false });
  ({ publicBytes: size, maxPublicBytes: limit } = result);
} catch (error) {
  // Golden's build check throws instead of returning the totals over budget.
  const match = /^Static output (\d+) exceeds (\d+) byte budget$/.exec(error.message);
  if (!match) throw error;
  size = Number(match[1]);
  limit = Number(match[2]);
}
const headroom = limit - size;
const message = `Golden static headroom ${headroom} bytes (${size} of ${limit} used)`;
console.log((headroom < 2_000_000 ? "::warning::" : "") + message);
