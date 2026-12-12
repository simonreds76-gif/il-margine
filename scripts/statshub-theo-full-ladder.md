# StatsHub full-ladder capture

The PC fixture collector lives outside this repository. The PR supplies its opt-in hook as `statshub-theo-fixture-hook.patch` and the adjacent `statshub-theo-full-ladder.cjs` module. The hook runs after the current fixture and Value Bets reads on the same signed-in page. Each eligible fixture gets one request per market within T−60 to T−40. There is no extra Windows task.

After merge approval, copy the module next to the PC collector's `fixture-props.js` and check the patch against that file before applying it from the collector directory. Review it against the current local copy if Dot has changed the collector. Set `STATSHUB_THEO_FULL_LADDER_DIR` for the existing fixture task to `D:\IlMargine\benchmark\statshub\theo-full-ladder`. The hook is disabled with the variable unset. The existing Value Bets requests and files use their original path.

Each gzip includes the raw response rows and pagination for each market, the actual market poll time, and deduplicated contract rows. Quoted unders use their own book and model values. The scanner's over price is stored on the over side and its horizon is retained on both sides when supplied. Conflicting duplicates stay in the raw page and are omitted from the normalized records. Incomplete pages or out-of-window reads remain in the capture for audit. Only valid market reads enter the forward research view.

During the same T−60 to T−40 window, the collector can make one follow-up attempt for failed market reads. It records the attempt before reading, then updates the original gzip atomically and retains each retried market's prior attempt for audit. Successful markets keep their original rows and timestamps. Sign-in, access and rate-limit stops leave the capture partial for review.
