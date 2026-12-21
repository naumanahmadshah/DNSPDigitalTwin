# Development guide

How to change Asset Atlas safely: the edit and test loop, the end-to-end tests, where things live, the conventions the code keeps, and
how to read the fault reports the browser sends.

## The loop

1. Edit the code.
2. Redeploy with the same command you deployed with. When the data exists it redeploys the code, re-runs the Lakebase step and
   restarts the app, in about 5 to 10 minutes:
   ```bash
   ./deploy.sh --host https://<workspace-url> --catalog <catalog> [--schema <schema>]
   ```
3. Run the tests for what you changed, then the full suite (see below).

Some changes need more than a code redeploy:

| You changed | Also do |
|---|---|
| A pipeline table (`pipelines/*.py`) | Start a pipeline update (`databricks pipelines start-update <pipeline id> -p <profile>`), or redeploy with `--rebuild` to rebuild everything. |
| Removed a pipeline table | The pipeline marks it inactive but does not drop it. Drop it once with `DROP MATERIALIZED VIEW <catalog>.<schema>.<table>`. |
| The generator or `config/atlas.json` | Redeploy with `--rebuild`. |
| A Lakebase table (`serving/lakebase_*.sql`) | Nothing more: the Lakebase step runs the DDL on every deploy. A table you remove from the DDL is not dropped from existing deployments; drop it there once. |
| The synced gold list (`serving/tables*.py`) | Nothing more: new tables are synced, and tables no longer listed are removed, on the next deploy. |

## The tests

`tests/e2e.py` drives a running deployment's API the way the screens do, with a bearer token from the Databricks CLI. Every test
checks both the status and the content, and tests that change state put it back afterwards.

A run works against the live demo, so it labels its requests (header `X-Atlas-Test-Run`), and the app records what the run does as the
run's own (`core.who`). What a test cannot put back through the API is removed when the run ends, through
`POST /api/presenter/purge_tests` (`app/testdata.py`):
- Vegetation work packages taken through a full cycle, with their tasks, photos, exceptions, completions, audits and reissues.
- Uploaded asset photos and the current-photo choices made with them.
- Field reports, fusion decisions and alert history.
- Notices, with their messages, exclusions and drafting runs.
- The wording a test tried on a notice, which is put back.

Only rows with the run's label or the suite's "E2E" marker are touched. `--keep-residue` leaves them to look at, and Reset demo removes
them too.

```bash
python3 tests/e2e.py --app https://<app-url> --profile <cli-profile> --keep-going
python3 tests/e2e.py --app https://<app-url> --profile <cli-profile> --only vegetation,assets
```

**Groups**

The groups run in this order:
- meta, situations, network, scene, resources, field, hierarchy, notices.
- customers, operations, fieldreports, assets, engineering, grid, planning, vegetation, search.
- demo, always last.

**Run the demo group only on a deployment you are prepared to reset.** Its reset closes the trip alerts and clears the runtime state:
raised jobs, stand-downs, overrides, field status, holds, live crew positions, live outages and the customer message outbox. It then
puts back the outages in progress at the snapshot, and removes the test records.

**Results**

| Result | Meaning |
|---|---|
| PASS | The assertions held. |
| FAIL | An assertion failed. The run stops at the first FAIL unless `--keep-going` is given. |
| KNOWN | A failure recorded as a known bug (none at present). |
| SKIP | A precondition is absent in the live data. Most alert tests skip on a fresh deployment until live ingestion has raised alerts. |
| INFO | An informational probe that never fails. |

**Options**
- `--only <groups>` runs only the named groups, comma-separated.
- `--keep-going` carries on after a failure.
- `--keep-residue` leaves the run's records in the demo instead of removing them at the end.
- `--live` also switches live data ingestion on for five minutes and off again, which starts the live engine.
- `--full-planning` drafts and accepts the remaining planning steps and releases two bundles of the works plan. By default the planning
  group drafts only the forecast and deletes its programme at the end. A release raises field jobs that cannot be withdrawn through the
  API, so use it only on a deployment you can reset.
- `-v` prints every note as it is recorded.

**Expected results:** the suite has 172 tests. On 20 December 2026, against the demo with live ingestion off, 161 passed, 10 skipped
(their preconditions, such as an open storm alert, were absent from the live data), 1 was informational and none failed.

## Where things live

| To change | Look in |
|---|---|
| A screen | `app/static/<screen>.js` (with `ui.js` for shared pieces and `glossary*.js` for help text), and its API in `app/<feature>.py` and `app/routes_<feature>.py`. |
| Field staff management or the field app | `app/rm/` (data, rostering solver, dispatch, field API) and `app/static/rm.js`, `field.js`. |
| The vegetation contractor app | `app/static/contractor.js` and the contractor section of `app/vegetation.py`. |
| What an alert shows | `app/situations.py`, the `_detail_<type>` function for its type. |
| When an alert is raised | `ops/detector.py` (detected alerts), `ops/live.py` (feeder trips) and `app/overdue.py` (crews overdue on emergency jobs). |
| Asset 360 | `app/engineering.py` and `app/routes_engineering.py`, with `app/static/asset360.js` and `sld.js`. |
| The Asset Summary | `app/asset_summary.py` (the prompt and the limits on its length) and `app/static/summary.js`. |
| The fusion | `ops/engineering.py` (the rules and the agents), `pipelines/engineering.py` (the engineering marts) and `app/static/fusion.js`. |
| The zoom out | `app/grid.py` and `app/routes_grid.py`, with `app/static/zoom.js`, `fog.js`, `spanlines.js` and the hand-over in `scene3d.js`. |
| A 3D site view | `app/scene.py` (what is at a site) and `app/static/scene3d.js` (how it is laid out and drawn). |
| A gold table | `pipelines/gold.py` and the domain files beside it (`customers.py`, `planning.py`, `vegetation.py`, `finance.py`, `engineering.py`, `grid.py`). |
| What the app can read from gold | `serving/tables.py` and the `tables_*.py` files beside it. |
| The app's own tables | `serving/lakebase_*.sql`, and `generator/records.py` for the live streams. |
| What Genie knows | `serving/build_genie.py` (its tables, instructions and example questions). |
| The network itself | `config/atlas.json` and `generator/`; the national grid in `generator/grid_ref.py`. |

## Conventions

- **No codes on screen.** Every code shown to a person goes through its label. The labels live in the gold reference table
  `ref_label`, built in the pipeline; the app modules keep a fallback copy. Never format a code for display in the front end.
- **Professional wording.** Text on screen is plain and precise, never cryptic. Counts carry their noun ("1 crew", "3 crews"), a list
  says how it is ordered, explanations sit behind the "i" tip, and the AI is named generically, never by its model.
- **Describe every structure.** Every Lakebase table and column has a `COMMENT ON` (the live streams carry theirs in their specs), and
  every gold table and column has a comment.
- **No dead code.** Remove a route, table, file or label when nothing uses it any more.
  - `ruff check --select F` must report only the pipeline's `spark` global.
  - Every route must be called by a screen.
  - Every table must be read by something.
- **Models are configuration.** Read them from `ATLAS_LLM`, `ATLAS_LLM_PLAN` and `ATLAS_LLM_VISION`, which the deploy sets. The model
  names written in the code are fallbacks for a local run only.
- **The app reads Lakebase only.** It never queries the lakehouse directly. If a screen needs a gold table, add it to the synced list.

## Reading the browser's fault reports

The browser reports faults to the app's log, so a fault seen on one machine can be found afterwards. Each report is one line starting
`client:`, with the person (and the test run, for the suite) and a JSON body naming the event, the address and how the view stood.

| Event | Sent by | Meaning |
|---|---|---|
| `script_error`, `unhandled_rejection` | `app.js` | A script error in the page, with its message and where it happened. Each different message once, up to 20 a page load. |
| `paused_without_map` | `scene3d.js` | A 3D view was left paused for a zoom out map that had gone; it came back down into its site. |
| `haze_recovered` | `scene3d.js` | A 3D view was left in its haze with nothing under way; the haze lifted. |
| `zoom_out_released` | `scene3d.js` | A zoom out stayed opening with no map; it was let go. |
| `drawing_restarted` | `scene3d.js` | A 3D view on the screen had stopped drawing; the drawing loop started again. |
| `frame_fault` | `scene3d.js` | A step of a frame threw (an animation, the lineworker, the drawing); the step was let go. The first three each site. |

The 3D view sends at most 40 reports a page load. To read them:

```bash
databricks apps logs <deployment name> -p <profile> --search "client:" --tail-lines 0
```

A plain `databricks apps logs` shows only the last few hundred lines, so search for `client:` rather than scrolling.

## Tools (local only, not deployed)

- **Phone demo.** `tools/field_demo.sh` puts the field app on an audience's phones from your laptop. It runs `tools/field_relay.py`
  behind a public tunnel, and prints the link and a QR code in your terminal (also saved as an image). The relay forwards only the field
  app and its API, adding your Databricks login. The deployed app itself has no phone demo option.
- **Reference geography.** `tools/ref/build_ref.py` rebuilds `generator/ref/` (localities with postcodes, and a ground elevation
  grid) from public sources. The outputs are committed, so the setup job never needs the internet.
- **Image library.** `tools/render_evidence.mjs` renders the pictures the evidence generator starts from (`generator/media/`, committed):
  every site from the street, in the yard and from a drone, and its transformers, bays, capacitor banks and pole-mounted devices close up,
  from the 3D site view in photo mode (`?photo=1`: natural colour, no ink, tags or lineworker). Run it against a deployed app when the
  models or site layouts change: `PLAYWRIGHT_DIR=<folder with playwright> node tools/render_evidence.mjs --app <url> --profile <profile>`.
  The thermal images, site photos and drone pictures on the volume are made from it at deploy time (`generator/evidence.py`).
- **Fusion rules.** `ops/engineering.py` keeps the matching rules as plain functions over rows (`fuse_lims`, `fuse_thermal` and the
  rest), so they can be checked locally against the generator's ground truth. The deploy writes the ground truth to the landing volume
  (`_generator/engineering_truth.json`); copy it from a deployed volume to check the rules without a deploy.
- **3D models and icons.** These were generated with Meshy and compressed with glTF-Transform into `app/static/models_web` and
  `app/static/icons`. The generation tooling and its source art are not part of this repository.
