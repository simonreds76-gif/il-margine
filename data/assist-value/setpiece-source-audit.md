# Assist Value Set-Piece Source Audit

Fetched at UTC: `2026-11-29T16:10:00+00:00`

## Decision

Overall: **PASS_SOURCE_LAYER**

- RotoWire public player pages are accepted as the primary Big-5 role source if every team returns a set-piece block.
- Official FPL API is accepted as the Premier League validator if it returns current set-piece order fields.
- SetPieceTakers is rejected as a live primary while row timestamps are stale and CSV export is disabled.
- RotoWire week numbers can exceed domestic league matchweeks, so the feed is a role source, not a league-only historical-volume source.

## RotoWire

- Teams with set-piece blocks: `96/96`
- Player role rows extracted: `809`

| League | Teams OK | Teams | Role rows | Max latest week |
|---|---:|---:|---:|---:|
| bundesliga | 18 | 18 | 129 | 16 |
| epl | 20 | 20 | 161 | 17 |
| la-liga | 20 | 20 | 185 | 19 |
| ligue-1 | 18 | 18 | 157 | 17 |
| serie-a | 20 | 20 | 177 | 18 |

## FPL API

- Status: `PASS`
- Teams: `20`
- Players: `674`
- Players with set-piece role fields: `148`
- Registered season: `2026/27`
- Exact 20-team roster match: `YES`
- Snapshot valid until UTC: `2026-12-06T16:10:00+00:00`

## SetPieceTakers

- Pages checked: `15`
- Stale March 20 pages: `0`
- CSV-disabled pages: `0`
- Decision: `REJECT_AS_LIVE_PRIMARY`

## Top Last-5 Corner Role Shares From RotoWire

| League | Team | Player | Last-5 corner share | Season corner share | Corner total |
|---|---|---|---:|---:|---:|
| bundesliga | Eintracht Frankfurt | Fares Chaibi | 100.0% | 68.0% | 34 |
| bundesliga | RB Leipzig | David Raum | 100.0% | 93.44% | 57 |
| serie-a | Como | Luis Milla | 100.0% | 71.43% | 45 |
| ligue-1 | Lens | Florian Thauvin | 95.45% | 84.71% | 72 |
| serie-a | Frosinone | Giacomo Calo | 94.12% | 96.0% | 72 |
| bundesliga | FSV Mainz 05 | Nadiem Amiri | 93.75% | 97.14% | 34 |
| ligue-1 | AJ Auxerre | Romain Faivre | 92.31% | 68.29% | 28 |
| bundesliga | SV 07 Elversberg | Felix Keidel | 91.3% | 94.44% | 34 |
| ligue-1 | Brest | Joris Chotard | 90.0% | 92.11% | 35 |
| ligue-1 | Paris FC | Pablo Pagis | 90.0% | 72.09% | 31 |
| bundesliga | Bayer Leverkusen | Aleix Garcia | 89.66% | 91.03% | 71 |
| epl | Liverpool | Dominik Szoboszlai | 89.47% | 59.57% | 56 |
| la-liga | Valencia | Javi Guerra | 85.0% | 43.4% | 23 |
| bundesliga | FC Augsburg | Fabian Rieder | 83.33% | 40.0% | 18 |
| bundesliga | FC Schalke 04 | Adil Aouchiche | 83.33% | 75.0% | 27 |

## Outputs

- `/home/runner/work/il-margine/il-margine/data/assist-value/rotowire-setpiece-roles.csv`
- `/home/runner/work/il-margine/il-margine/data/assist-value/rotowire-source-status.csv`
- `/home/runner/work/il-margine/il-margine/data/assist-value/fpl-setpiece-roles.csv`
- `/home/runner/work/il-margine/il-margine/data/assist-value/fpl-player-roster.csv`
- `/home/runner/work/il-margine/il-margine/data/assist-value/fpl-source-status.json`
- `/home/runner/work/il-margine/il-margine/data/assist-value/setpiecetakers-source-status.csv`
- `/home/runner/work/il-margine/il-margine/data/assist-value/setpiece-source-audit.json`

## Production Guard

No public Assist Value Lab picks are authorised by this audit. This only proves the source layer is viable enough to build a shadow model.
