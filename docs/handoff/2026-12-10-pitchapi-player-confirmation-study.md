# Proposed PitchAPI player confirmation rule

**Recommendation for Claude: keep these 1,960 items open.** The proposed rule would confirm zero on the first private player write of 10 December. Of the 1,960 items, 1,940 have no stored candidate, ten have one and ten have more than one. Every single-candidate item shares that candidate with another open PitchAPI ID. All 110 current PitchAPI club links are probable, so club identity would also need independent confirmation before it could support a confirmed player link.

Require one stored candidate, a confirmed canonical identity and a unique PitchAPI claim in both directions. Require the exact accent-folded full primary name, a unique confirmed club spell on the match date and a single ordered fixture with both clubs confirmed. Confirmed sheets from both sources must place the unique player on the same side. All confirmed PitchAPI appearances examined must pass. A conflicting known date of birth, ambiguous fixture, prior dispute or competing player ID keeps the item open. The study only reads its inputs and prints results. Applying a rule to the writer requires Claude’s separate approval.

## Results by first blocking reason

| Reason | Items |
|---|---:|
| No exact primary name with a confirmed club spell on the observed date | 1,473 |
| No exact primary name in the map | 466 |
| Another open PitchAPI ID claims the same player | 10 |
| Multiple candidates | 10 |
| Existing old-log dispute | 1 |

## Twenty review examples

The examples come from the committed review queue. The sampler orders PitchAPI IDs by a reproducible hash, then takes turns across reason groups. This gives the rare dispute a place in the sample. The date and club describe the latest recorded PitchAPI appearance examined, rather than a verified transfer or career claim.

| Reason | PitchAPI spelling | Recorded club | Latest appearance | Stored candidate names |
|---|---|---|---|---|
| Another open PitchAPI ID claims the same player | José Copete | Valencia | 2026-12-06 | José Copete |
| Another open PitchAPI ID claims the same player | David Podar-Știube | FC Bayern München | 2026-12-04 | David Podar-Știube |
| Another open PitchAPI ID claims the same player | Raúl Moro | Osasuna | 2026-12-06 | Raúl Moro |
| Another open PitchAPI ID claims the same player | Eddy Kouadio | Monza | 2026-12-05 | Eddy Kouadio |
| Another open PitchAPI ID claims the same player | Javi Puado | Espanyol | 2026-12-04 | Javi Puado |
| Existing old-log dispute | Otávio | Eintracht Frankfurt | 2026-10-10 | — |
| Multiple candidates | Iván Alonso | Rayo Vallecano | 2026-12-09 | Iván Balliu / Ivan Alonso Martin |
| Multiple candidates | Adrián Pérez | Sevilla | 2026-12-07 | Adrián Pérez / Adrian Perez |
| Multiple candidates | Raúl García | Osasuna | 2026-12-06 | Rubén García / Raúl García de Haro / Raúl Moro |
| Multiple candidates | Souleymane Touré | Lorient | 2026-12-05 | Souleymane Faye / Isaak Touré |
| Multiple candidates | David Santos Daiber | FC Bayern München | 2026-12-04 | David Daiber / David Podar-Știube |
| No exact primary name with a confirmed club spell on the observed date | Jean-Ricner Bellegarde | Wolverhampton | 2026-05-17 | — |
| No exact primary name with a confirmed club spell on the observed date | Ben Wilson | Coventry City | 2026-08-21 | — |
| No exact primary name with a confirmed club spell on the observed date | Romain Esse | Crystal Palace | 2026-01-04 | — |
| No exact primary name with a confirmed club spell on the observed date | Mert Durmush | Pisa | 2025-08-30 | — |
| No exact primary name with a confirmed club spell on the observed date | Ismael Bekhoucha | Getafe | 2026-05-23 | — |
| No exact primary name in the map | Alejandro Panach | Valencia | 2026-09-20 | — |
| No exact primary name in the map | Alessandro Ciardi | Parma | 2025-11-02 | — |
| No exact primary name in the map | Nil Torreguitart | Mallorca | 2025-12-13 | — |
| No exact primary name in the map | Julián Malatini | SV Werder Bremen | 2026-08-30 | — |

## Reproduce the study

Run from the source checkout. The command prints aggregate counts and the 20 samples to stdout.

```sh
python scripts/pitchapi_review_study.py --archive <verified-private-checkout> --golden <golden-spelling-inputs> --as-of 2026-12-10
```
