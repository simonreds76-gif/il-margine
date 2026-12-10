# Goalscorer board checks, 10 December 2026

Read-only research scripts behind `docs/research/goalscorer-held-80-20261210.md` and
`docs/research/goalscorer-role-basis-20261210.md`. They read the repo's own match data and print totals.
Nothing here is run by a scheduled job or read by the site.

    python scorer_calibration.py <repo> rows.json        # walk-forward calibration of the board model
    python scorer_checks.py <repo> rows.json             # bench share, minutes, history depth
    python scorer_role_basis.py <repo> out.json          # the registered role-basis test
    python scorer_replay_held80.py <repo> <old files> out.json   # the 80 held forecasts of 4 Dec

`<old files>` is `data/goalscorer` as it stood at commit 8b1fa59e2c (4 Dec 2026, 17:27 GMT): the four line-up
files, the old model's forecast files, the four live comparison files and the penalty taker lists.

Second price test (`docs/research/goalscorer-price-test-20261210.md`), totals only:

    python scorer_price_test_second_run.py <main branch scripts> <pitchapi folder> <lines folder> <archive prices/odds-api-io> out.json

`<lines folder>` holds the football-data files named as the registered test expects (`2526-E0.csv` ... `2627-F1.csv`).
