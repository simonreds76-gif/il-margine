# OddsPapi football history

Manual research only. Requires the audit helper from #772, Python 3.11+ and requests.
Use one private job directory on D: for the entire approved run, including resumes.
The catalogue and any earlier probe data stay private. Supply ODDSPAPI_API_KEY
through the existing secret loader. Do not put it on the command line or in logs.

1. Run the offline tests with `python -B -m unittest discover -s scripts/tests -p "test_oddspapi*.py"`.
2. After approval, call `python scripts/oddspapi_depth.py depth JOB --approved --catalogue CATALOGUE --saved FIXTURES`.
   CATALOGUE is the saved gzip JSON list of v4 football markets. FIXTURES is an optional list of
   earlier fixture files (arrays of fixture objects in JSON or gzip JSON).
   Look at months.csv for months without a settled match. See depth.csv for all eight
   markets per book on the first saved fixture per month, otherwise the earliest settled one.
3. Verify Bet365 lines in both leagues. With approval, run the same command using
   `bulk` and optionally `--seed AUDIT` for a previous audit directory with selected.gz
   and history-N.gz files. The two complete tournament lists from depth are reused.
   Use the same snapshot throughout. Only settled fixtures qualify.
4. Run `coverage` with the same job and catalogue for the extra four leagues.
   Only counts are retained per fixture in counts/ and coverage.csv. No raw price files.
5. Offline, run `python scripts/oddspapi_pack.py JOB CATALOGUE EMPTY_DESTINATION`.
   Use a new directory, which the packer creates. Verify the league and date range,
   counts and SHA256SUMS before staging only prices/oddspapi-history in the private archive.

Requests are serial. The local ledger is written before requests. Paid attempts stop at
3 for depth and 20 across stages, including failed paid attempts. Count free-route
429s conservatively. A rate limit permits one delayed retry following the server wait.
Quota exhaustion and other errors stop the stage. Inspect the ledger before resuming.
Never start a new job directory to bypass a cap. A running file protects each job.

The first observed month is a sample bound. It does not prove all earlier fixtures
lacked coverage. Open means first active observation. Close means last active before
the earlier of scheduled and actual start, with a separate withdrawal flag.
Treat the provider's bookings and 1X2 shots on goal as separate markets.
