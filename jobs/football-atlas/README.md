# Football / Manager Atlas weekly job code

Code for the "Football Atlas Weekly Pinnacle" workflow. Fix it here, on main.

The job still reads and commits its data on the data branch
(`codex/fair-odds-daily-pitch-20260908`). Before anything runs, the workflow puts
`jobs/football-atlas/scripts/` over that checkout's `scripts/` folder
(`scripts/atlas_job_code.py`). Identical files are left alone. Changed files are
marked skip-worktree and new files are excluded, so data commits never carry code.

When this folder was added on 16 Dec 2026, its files were byte-identical to the
data branch, so the job's behaviour did not change.

Since 24 Dec 2026 the job saves its checked archives to golden and stops there. The
21:00 UK "Nightly production deploy" publishes them. To make the job build and publish
the site itself again, set `PUBLISHER_DEPLOYS_NOW: '1'` on its update step.
