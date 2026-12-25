import { identityTraceIncludes } from "./scripts/identity-trace-config.mjs";
import type { NextConfig } from "next";
import fs from "node:fs";
import { createRequire } from "node:module";
import path from "node:path";
import { fileURLToPath } from "node:url";

const projectRoot = fs.realpathSync(path.dirname(fileURLToPath(import.meta.url)));
const formerPlayers: string[] = JSON.parse(fs.readFileSync(path.join(projectRoot, "src/data/atlas-former-players.json"), "utf8"));
const require = createRequire(import.meta.url);
const nextInstallRoot = fs.realpathSync(path.dirname(path.dirname(path.dirname(require.resolve("next/package.json")))));
const relativeProjectRoot = path.relative(nextInstallRoot, projectRoot);
const projectInsideNextInstallRoot =
  relativeProjectRoot === "" || (!relativeProjectRoot.startsWith("..") && !path.isAbsolute(relativeProjectRoot));
const compressedMatchupOutput = process.env.VERCEL === "1";

const nextConfig: NextConfig = {
  turbopack: {
    root: projectInsideNextInstallRoot ? nextInstallRoot : projectRoot,
  },
  // Keep unrelated tennis-model datasets out of the football monitor functions.
  // The goalscorer monitor now reads a compact snapshot payload instead of raw league trees.
  outputFileTracingExcludes: {
    "/api/fair-odds": [
      "./data/**",
      "./public/**",
      // The route reads only data/ files (listed in outputFileTracingIncludes);
      // its runtime path joins make the tracer sweep in the whole repo otherwise.
      "./scripts/**",
      "./docs/**",
      "./tests/**",
      "./db/**",
      "./research/**",
      "./data/goalscorer/**",
      "./data/corners-ou/**",
      "./data/team-shots/**",
      "./data/shortlist/**",
      "./data/exports/**",
      "./data/results-snapshot/**",
      "./data/sackmann/**",
      "./data/oncourt/games_atp.csv",
      "./data/oncourt/stat_atp.csv",
      "./data/oncourt/categories_atp.csv",
      "./data/oncourt/players_atp.csv",
      "./data/oncourt/tours_atp.csv",
    ],
    // Built once from the published archive; no function should carry the archive itself.
    "/return-atlas": ["./public/**", "./data/**", "./docs/**", "./scripts/**"],
    "/return-atlas/players": ["./public/**", "./data/**", "./docs/**", "./scripts/**"],
    "/return-atlas/players/[slug]": ["./public/**", "./data/**", "./docs/**", "./scripts/**"],
    "/return-atlas/sitemap.xml": ["./public/**", "./data/**", "./docs/**", "./scripts/**"],
    "/model-monitor/tennis": [
      "./data/assist-value/**",
      "./data/corners-ou/**",
      "./data/exports/**",
      "./data/football-form/**",
      "./data/goalkeeper-saves/**",
      "./data/goalscorer/**",
      "./data/oncourt/**",
      "./data/results-snapshot/**",
      "./data/sackmann/**",
      "./data/shortlist/**",
      "./data/team-shots/**",
      "./data/tennis-props/**",
      "./public/**",
      "./scripts/**",
      "./tml-data/**",
    ],
    "/model-monitor/goalscorer": [
      "./data/oncourt/**",
      "./tml-data/**",
      "./data/sackmann/**",
    ],
    "/model-monitor/goalscorer/lineups": [
      "./data/oncourt/**",
      "./tml-data/**",
      "./data/sackmann/**",
    ],
    "/api/model-monitor/goalscorer/penalty-watchlist": [
      "./data/oncourt/**",
      "./tml-data/**",
      "./data/sackmann/**",
    ],
  },
  outputFileTracingIncludes: {
    ...identityTraceIncludes,
    "/api/fair-odds": [
      "./data/backtest/calibration-params-2022-2026-review.json",
      "./data/backtest/strict-signals-spreadv1-live.csv",
      "./data/backtest/strict-signals-volume200-live.csv",
      "./data/backtest/strict-signals-challenger-ml-live.csv",
      "./data/backtest/challenger-ml-shadow-nearmiss.csv",
      "./data/backtest/strict-signals-clayv3-shadow-live.csv",
      "./data/backtest/strict-signals-clay_bo3-live.csv",
      "./data/backtest/tournament-segment-roi.csv",
      "./data/injured-players-tennisexplorer.csv",
      "./data/oncourt/today_atp.csv",
    ],
  },
  images: {
    remotePatterns: [
      { protocol: "https", hostname: "dutchopentournament.nl", pathname: "/wp-content/uploads/2023/07/Alec-Deckers-AD-15-juli-2023-Orange-Pictures.jpg", search: "" },
      { protocol: "https", hostname: "images.wimbledon.com", pathname: "/wide_nobg/*.png", search: "" },
      { protocol: "https", hostname: "a.espncdn.com", pathname: "/i/headshots/tennis/players/full/*.png", search: "" },
      {
        protocol: "https",
        hostname: "flagcdn.com",
      },
      {
        protocol: "https",
        hostname: "upload.wikimedia.org",
      },
    ],
  },
  async headers() {
    return [
      ...(compressedMatchupOutput ? ["/tennis-matchup/data/:version/:file(\\d+).json", "/tennis-matchup/data/:version/:file(\\d+).json.gz"].map(source => ({
        source,
        headers: [
          { key: "Content-Encoding", value: "gzip" },
          { key: "Content-Type", value: "application/json; charset=utf-8" },
          { key: "Cache-Control", value: "public, max-age=31536000, immutable, no-transform" },
        ],
      })) : []),
      { source: "/football-atlas/fixtures/evidence-:version.json", headers: [{ key: "Cache-Control", value: "public, max-age=31536000, immutable" }] },
      { source: "/manager-atlas/index-:version.json", headers: [{ key: "Cache-Control", value: "public, max-age=31536000, immutable" }] },
      {
        source: "/football-atlas/index-:version.json",
        headers: [{ key: "Cache-Control", value: "public, max-age=31536000, immutable" }],
      },
      {
        source: "/return-atlas/data/:version/:path*",
        headers: [{ key: "Cache-Control", value: "public, max-age=31536000, immutable" }],
      },
      {
        source: "/return-atlas/assets/:path*",
        headers: [{ key: "Cache-Control", value: "public, max-age=31536000, immutable" }],
      },
      {
        source: "/brand/20260913/:path*",
        headers: [{ key: "Cache-Control", value: "public, max-age=31536000, immutable" }],
      },
      {
        source: "/drop-shot-desk",
        headers: [{ key: "X-Robots-Tag", value: "noindex, nofollow, noarchive" }],
      },
      {
        source: "/api/:path*",
        headers: [
          {
            key: "X-Robots-Tag",
            value: "noindex, nofollow, noarchive",
          },
        ],
      },
      {
        source: "/admin/:path*",
        headers: [
          {
            key: "X-Robots-Tag",
            value: "noindex, nofollow, noarchive",
          },
        ],
      },
    ];
  },
  async redirects() {
    return [
      { source: "/penalty-takers/la-liga/villareal", destination: "/penalty-takers/la-liga/villarreal", permanent: true },
      { source: "/atp-tennis", destination: "/tennis-tips", permanent: true },
      { source: "/fair-odds-lab/world-cup", destination: "/fair-odds-lab", permanent: true },
      { source: "/resources/roger", destination: "/return-atlas", permanent: true },
      // Each calculator has its own page. The old tabs were /calculator?tool=...
      ...Object.entries({ kelly: "kelly", clv: "closing-line", margin: "no-vig", returns: "returns" }).map(([tool, page]) => ({
        source: "/calculator", has: [{ type: "query" as const, key: "tool", value: tool }], destination: `/calculator/${page}`, permanent: true,
      })),
      // Short addresses for posts: ilmargine.bet/players/jannik-sinner
      { source: "/players", destination: "/return-atlas/players", permanent: true },
      // Players who stopped playing have no page. Not permanent: a comeback brings the page back.
      ...formerPlayers.flatMap(slug => [`/return-atlas/players/${slug}`, `/players/${slug}`]).map(source => ({ source, destination: "/return-atlas/players", permanent: false })),
      { source: "/players/:slug", destination: "/return-atlas/players/:slug", permanent: true },
      ...[
        ["aston-villa-evt_20260901_aston-villa_departure", "aston-villa"],
        ["leeds-evt_20260901_leeds_departure", "leeds"],
        ["manchester-city-evt_20260901_manchester-city_departure", "manchester-city"],
        ["fulham-evt_20260901_fulham_departure", "fulham"],
        ["newcastle-united-evt_20260901_newcastle-united_current_review", "newcastle-united"],
        ["bournemouth-evt_20260901_bournemouth_current_review", "bournemouth"],
      ].map(([oldSlug, slug]) => ({
        source: `/penalty-takers/epl/${oldSlug}`,
        destination: `/penalty-takers/epl/${slug}`,
        permanent: true,
      })),
    ];
  },
  async rewrites() {
    return { beforeFiles: compressedMatchupOutput ? [{
      source: "/tennis-matchup/data/:version/:file(\\d+).json",
      destination: "/tennis-matchup/data/:version/:file.json.gz",
    }] : [], afterFiles: [
      // Bing Webmaster verification: serve XML with correct Content-Type at exact URL
      { source: "/BingSiteAuth.xml", destination: "/api/bing-auth" },
    ], fallback: [] };
  },
};

export default nextConfig;
