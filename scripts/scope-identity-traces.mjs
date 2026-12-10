import fs from "node:fs";
import path from "node:path";

const pack = "./data/identity/map.json.gz";
const packPath = path.resolve(pack);
const present = fs.existsSync(packPath);
const { config } = JSON.parse(fs.readFileSync(".next/required-server-files.json", "utf8"));
const readers = Object.entries(config.outputFileTracingIncludes)
  .filter(([, files]) => files.includes(pack))
  .map(([route]) => route);
if (!readers.length) throw new Error("No routes configured to read the identity map");

const app = path.resolve(".next/server/app");
let retained = 0;
// Next 16 can expand the homepage include into every route trace. Match the
// complete route here and preserve every other file in each production trace.
for (const relative of fs.globSync("**/*.js.nft.json", { cwd: app })) {
  const route = "/" + path.dirname(relative).split(path.sep).filter((part) => part !== ".").join("/");
  const tracePath = path.join(app, relative);
  const trace = JSON.parse(fs.readFileSync(tracePath, "utf8"));
  const isMap = (file) => path.resolve(path.dirname(tracePath), file) === packPath;
  const traced = trace.files.some(isMap);
  if (present && readers.some((pattern) => path.posix.matchesGlob(route, pattern))) {
    if (!traced) throw new Error("Missing identity map in reader trace for " + route);
    retained++;
  } else if (traced) {
    trace.files = trace.files.filter((file) => !isMap(file));
    fs.writeFileSync(tracePath, JSON.stringify(trace));
  }
}
if (present && !retained) throw new Error("No emitted reader traces contain the identity map");
console.log("[identity-trace] Map retained in " + retained + " reader traces");
