# Historical player registration

This one-time tool runs on an isolated private match archive checkout. It does not run on a schedule or as part of a site build. Merging the code does not register anyone.

## Preview

Use an up-to-date, clean, dedicated branch from private archive main. Include identity/players.json, identity/decisions.jsonl, identity/review.json and registry/players.json. Use the exact compressed registration review from the merged history archive. The command checks its SHA-256 before reading proposals. Keep both checkouts and the report outside the public repository.

From the scripts directory run `python -B football_history_registration.py --archive PRIVATE_CHECKOUT --review PRIVATE_SNAPSHOT`. No files change. Check the before, new and existing totals. Any conflicting claim stops the entire operation. Investigate conflicts using private evidence and a new review. Never edit the pinned snapshot to force it through.

## After separate approval

Verify the national roster corrections in the latest map first. Repeat the preview on the current archive tip. Use the same command with `--apply-plan DIGEST_FROM_PREVIEW` only on the isolated branch. The plan expires at UTC midnight and binds the reviewed input, current map, registry, decisions, disputes and proposed output. A stale plan requires another preview.

The normal allocator reserves IDs above the highest existing one. Each addition retains its evidence reference. A historical fixture team does not establish an active club spell. Secondary IDs, photos, club spells and model eligibility remain for their respective evidence checks.

Inspect the private diff. Only identity/players.json should change, with no edits to existing assignments. Repeat the preview and require zero additions. Use a separate private archive PR for the generated data. If main advances, rebuild on its current tip and recheck the allocation. Never resolve concurrent ID allocations by joining two generated diffs. The tool has no network or publishing operation.

Before the data PR merges, discarding that private branch rolls back the import. Once issued, IDs must remain reserved. Handle any later corrections through the normal map review process.
