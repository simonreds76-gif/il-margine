# Private daytime odds collection

This is the collector on main. The private website and the tennis desk are separate. Leave the workflow at one writer. Run the existing workflow manually for a restart only. Do not run another local or hosted collector on the key.

- The hourly trigger at minute 46 from 06:46 through 22:46 Europe/London keeps a successor queued for each bounded worker. A worker lasts up to 165 minutes. Cron delivery may be late. A new worker restores the prior ledger and waits for the next eligible scan.
- Core 09:00–23:00 UK targets 3,900 calls over 14 hours. Spare 07:00–09:00 time uses at most 320 and yields first when the previous 24 hours are busy. There are no new desk requests outside 07:00–23:00. The independent health probe is unchanged.
- The shared desk ledger caps 4,500 calls per rolling 24 hours and 48 per minute. Every scan rediscovers every scheduled league, today and tomorrow UTC. The cost of all pages and batches sets the following interval. It also waits at least 90 seconds from completion and honours provider backoff. An insufficient allowance stops before the odds batches rather than silently dropping leagues.
- The existing GitHub secrets are INFERSPORTS_API_KEY, NEXT_PUBLIC_SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY. The private site must use that same storage project and service key. No service secrets or raw data belong in Actions logs, Git, artifacts or public routes.
- The private odds-drop-state bucket holds an encrypted rolling SQLite checkpoint and a separate pre-request reservation. A restart after an interrupted write charges the reserved calls conservatively and breaks continuity across both sports. A missing or unreadable checkpoint fails closed. Do not delete or replace live state to clear a cooldown. Preserve the original key for controlled re-encryption during rotation.
- The working checkpoint retains 24 hours plus 20 minutes of lookback. It is operational state. The permanent archive is one encrypted file per UK betting day (05:00 to 05:00) in the same bucket, archive/YYYY-MM-DD.bin, holding every odds change, chart run and fixture; it is saved hourly and completed next morning. On very busy days the desk file shows fewer hours instead of stopping the collector. Only a compressed encrypted pair of derived snapshots enters the separate private odds-drop-private bucket. The first scan of each worker verifies readback. Local UK comparison files are read from the site branch. The collector never calls a UK source.
- A storage answer that looks temporary (busy, timed out, connection dropped) is asked again up to four times. A checkpoint or desk file still not saved is repeated before the next scan, at 15, 30, 60 and 120 seconds, and no new scan starts until it is saved. A reservation that cannot be saved defers that scan. If the worker does stop, its last line gives the reason in fixed words: a status and the bucket and file name, never an address, key or reply text.
- To pause, disable Private odds drop collector in Actions and cancel active and queued runs. To resume, enable the workflow and dispatch once on main. Confirm both receipt times advance, the same scan is present for both sports and the desk marks late or incomplete snapshots. Do not infer that a quote is executable.

Run the offline checks under Python 3.12 with requests and cryptography installed.

```
python -m unittest discover -s scripts/tests -p 'test_odds_drop*.py'
```
