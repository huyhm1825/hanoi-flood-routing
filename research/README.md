# Research pipelines and reproducibility

Run commands from the repository root with `backend/.venv/Scripts/python.exe` after installing the runtime dependencies. Offline research does not require the application database.

## Included resources

The repo includes source pipelines, protocols, selected inference bundles and replay examples. It does not include the full raw training archive or all intermediate tables/caches. Application startup uses the bundled models and does not require retraining. See [PROJECT_SCOPE.json](../PROJECT_SCOPE.json) and [data provenance](../PROVENANCE.md).

The sequence below describes the original depth-forecast pipeline. Full reproduction requires downloading the permitted source data and creating intermediate outputs in order. Do not assume historical caches or local lock files are present in a fresh clone.

The research test suite includes an optional regression check for `research_revision/scripts/03_benchmark_routing.py`. That historical script is not bundled, so its test is explicitly skipped unless the file is supplied at that repository-relative path. A skipped test does not count as verified behavior.

```powershell
& backend/.venv/Scripts/python.exe -X utf8 -u -m research.fetch --workers 2
& backend/.venv/Scripts/python.exe -X utf8 -u -m research.prepare --aggregate-only
& backend/.venv/Scripts/python.exe -X utf8 -u -m research.prepare
& backend/.venv/Scripts/python.exe -X utf8 -u -m research.forecast --phase all
& backend/.venv/Scripts/python.exe -X utf8 -u -m research.alerts
& backend/.venv/Scripts/python.exe -X utf8 -u -m research.ablation
& backend/.venv/Scripts/python.exe -X utf8 -u -m research.routing_benchmark --phase all
& backend/.venv/Scripts/python.exe -X utf8 -u -m research.routing_audit
& backend/.venv/Scripts/python.exe -X utf8 -u -m research.integration
& backend/.venv/Scripts/python.exe -X utf8 -u -m research.bundle
& backend/.venv/Scripts/python.exe -X utf8 -u -m research.replay
& backend/.venv/Scripts/python.exe -X utf8 -u -m research.figures
& backend/.venv/Scripts/python.exe -X utf8 -u -m research.figures_ai
& backend/.venv/Scripts/python.exe -m pytest -q research/tests
```

`fetch` requires network access and approximately 4.46 GB of raw storage. Follow source data-use restrictions before downloading or redistributing data. Routing collection can contact external services; `--phase evaluate` uses already collected route responses. Run `routing_audit` after evaluation to obtain valid affected denominators rather than interpreting the raw historical summary as the final result.

Protocol/data/code/config hashes must match. Archived runs require the exact source/config revision recorded in their locks, including explanatory text in byte-hashed files. Changes to preprocessing, model selection or splits require a new version and output directory; do not delete locks or reuse inspected test data as an independent evaluation. Dependencies are pinned in `requirements-runtime.txt`; experiment manifests record the environment used for each result.

Figures are written to `research_revision/output/analysis/figures`. The optional `research.references` utility verifies bibliographic metadata against Crossref and writes to `research_revision/output/analysis/references`; metadata checks do not verify the claims in a source. These utilities need their input result tables or network access respectively and are not needed to run the web application.

## Forecast branches and interpretation

- `research/`: depth regression, classification, hybrid alerts and routing evaluation.
- `research_horizons/`, `research_pluvial/`: horizon comparisons and rain-related flood-event experiments.
- `research_raw_v2/`: additional raw-reading, sample-age and within-bin features. Added features have not improved event detection in the recorded comparison.
- `routing_review/verify_frozen.py`: standalone replay of the bundled route-ranking evaluation, without downloading the raw training data.

Persistence was selected by validation bMAE in the depth-regression comparison; lower overall error from other models did not imply lower wet-target error. Hybrid alerts trade missed events against false alerts. The rain-related study uses 10 minutes as the primary horizon, 15 for comparison and 30 for exploration. Keep event metrics distinct from time-bin metrics.

Budget120 is integrated into the application. Its recorded results concern a finite candidate pool; they do not establish network-wide optimality. Physical-device performance, arrival-time safety and transfer of NYC forecast performance to Hanoi are not validated.

Start the application with `MO_PROJECT.bat` after initial setup. Web/API ports are `5184/8011`. See [forecast integration](../docs/research-integration.md) for replay and model endpoints, and run `backend\.venv\Scripts\python.exe VERIFY.py` from the repo root for the bundled-runtime checks after startup.
