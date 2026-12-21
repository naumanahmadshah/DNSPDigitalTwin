# Architecture guide

Asset Atlas is one Databricks deployment with two sides: an analytical lakehouse and an operational database. They are joined
in both directions:
- **Analytical side (Unity Catalog):** the source systems land, are refined and become gold.
- **Operational side (Lakebase Postgres):** the app reads synced gold and keeps its own records.
- **Gold to Lakebase:** synced tables carry gold into Lakebase.
- **Lakebase to the lakehouse:** the change data feed carries the app's records back into the lakehouse.

```mermaid
flowchart LR
  subgraph Land["1. Land"]
    GEN["Generator<br>(setup job)"]
    FEED["Public feeds<br>(feeds job)"]
    VOL["Volumes<br>landing, feeds"]
  end
  subgraph Refine["2. Refine (Lakeflow pipeline and jobs)"]
    BRZ["Bronze<br>77 tables"]
    SLV["Silver<br>79 tables"]
    GLD["Gold<br>88 marts"]
    FUS["Fusion<br>(fusion job)"]
    ML["ML scores<br>(ml job)"]
  end
  subgraph Serve["3. Serve (Lakebase)"]
    SYN["serving schema<br>81 synced gold tables"]
    REC["atlas, rm, app, live, media<br>the app's records"]
    LIVE["Live engine<br>(live job)"]
  end
  subgraph Use["4. Use"]
    APP["Databricks App"]
    GENIE["Genie spaces"]
  end
  GEN --> VOL
  FEED --> VOL
  VOL --> BRZ --> SLV --> GLD
  SLV --> FUS --> GLD
  GLD --> ML --> GLD
  GLD -- synced tables --> SYN
  LIVE --> REC
  SYN --> APP
  REC <--> APP
  REC -- "change data feed<br>(live streams)" --> BRZ
  REC -- "change data feed<br>(app records)" --> SLV
  GLD --> GENIE --> APP
```

## The app

A [Databricks App](https://docs.databricks.com/aws/en/dev-tools/databricks-apps/): a FastAPI back end serving a front end written
in plain JavaScript modules, with no build step.

- **Back end (`app/`).**
  - `main.py` mounts the routes. The feature modules each keep their logic and their SQL; the `routes_*.py` files expose them:
    - `views` (the read models of the main screens), `situations` (each alert type's detail and plan), `operations`, `customers`,
      `notify` (customer notices), `planning`, `vegetation`, `assets` (asset photos), `fieldreport` and `scene` (the 3D site scenes).
    - `engineering` (Asset 360), `asset_summary` (the Asset Summary) and `grid` (the zoom out: an asset's supply path and the levels
      it passes through).
  - `open_outages.py` and `overdue.py` start with the app. The first keeps the outages in progress at the snapshot anchored to now; the
    second watches every crew sent to an emergency until it reports.
  - `testdata.py` removes what the test suite leaves in the demo, at the end of a test run and on Reset demo.
  - `rm/` is field resource management: regions, crews, rostering, the dispatch solver and the field app's API.
  - `core.py` holds the shared plumbing: the Lakebase connection pool, cached queries, the audit log and the actor of each change, the
    foundation model client, and starting the live and feeds jobs.
- **Front end (`app/static/`).**
  - `index.html` and `app.js` (the shell, the router, the Command Centre and Alerts), with one module per screen (`screens.js`,
    `ops.js`, `rm.js`, `vegetation.js`, `assets.js`, `customers.js`, `notify.js`, `plan.js` with `finance.js`, `impact.js` and others).
  - Shared helpers in `ui.js`, the "i" tips in `infotips.js`, plain-language help text in the `glossary*.js` files, and the loading
    scene in `lamplight.js`.
  - The 3D site views (`scene3d.js`) and the LiDAR span views (`lidar.js`) use Three.js, with compressed GLB models (`models_web/`);
    maps use Leaflet with OpenStreetMap tiles.
  - `behind.js` is the "Behind the scenes" panel on every screen: the data path the screen uses and the API calls it has made, with a
    link to the page that describes how each source would be ingested in production (`ingest.js`).
  - `asset360.js` is the Asset 360 window (one panel at a time), with the live single line diagram drawn by `sld.js`; `summary.js` is
    the Asset Summary window; `fusion.js` is the Data fusion tab of Asset management; the P&ID merge lives in the 3D site view.
  - `zoom.js` draws the zoom out, with `fog.js` and `spanlines.js` (see [The national grid](#the-national-grid-the-zoom-out)).
- **Phone apps.** `/field` (`field.js`, for crews) and `/contractor` (`contractor.js`, for vegetation contractors) are small installable
  web apps served by the same app. The contractor app queues its actions offline and sends them in one
  `/api/vegetation/contractor/sync` call when it has a connection. The field app draws crew routes with the public OSRM router.
- **Identity.** The app runs as its own service principal. The bundle grants it its Lakebase project, its SQL warehouse, its two jobs
  (live and public feeds), its three model endpoints and read access to the landing volume (drawings and pictures); the serving job
  grants it its Genie spaces. People sign in with their Databricks login. The contractor app has no sign-in of its own: the crew record
  names the actor on every write it makes. The test suite marks its own changes: it sends an `X-Atlas-Test-Run` header, and the actor of
  each change it makes is recorded as `<user> (test run <id>)` (`core.who`).
- **Data access.** The app reads only Lakebase, through a connection pool using an OAuth database credential refreshed every
  30 minutes, and files from the landing volume (read only, for the drawings, P&IDs and pictures). It never writes to the lakehouse.
- **AI.** Three Foundation Model API endpoints, one per role (fast drafting and speech, planning, vision), chosen by the deploy (see
  [the deployment guide](deployment.md#choosing-the-ai-models)) and passed to the app as `ATLAS_LLM`, `ATLAS_LLM_PLAN` and
  `ATLAS_LLM_VISION`. On screen the app names the AI generically, never the model.
- **Fault reports.** A script error in a browser, and each time a guard of the 3D view acts, writes one `client:` line to the app's log
  through `/api/client/log`, with the address and how the view stood (see
  [the development guide](development.md#reading-the-browsers-fault-reports)).

## Lakebase (the operational database)

Each deployment has its own [Lakebase](https://docs.databricks.com/aws/en/oltp/) project named after it, with PostGIS for the
spatial queries.

| Schema | Tables | What it holds | Fed to the lakehouse |
|---|---|---|---|
| `<schema>_serving` | 81 | Gold tables synced from Unity Catalog (snapshot sync), with PostGIS geography columns and indexes laid over them. The app's read model. | No (it comes from there) |
| `atlas` | 21 | Alerts and their events, recommendations and decisions, customer notices (with their exclusions) and the outbox, live outages, asset photos and the current photo of each asset, defect closures, planning programmes with their steps, selections and releases, the fusion review decisions, P&ID merges, asset summaries, job packages and the audit log. | Yes |
| `rm` | 15 | Field resource management: raised jobs, holds, stand-downs, overrides, field status, live crew positions, field reports, the watch on crews sent to emergencies, and the vegetation work packages, bay tasks, photos, exceptions, completions, audits and reissues. | Yes |
| `live` | 3 | The raw live streams as they arrive: SCADA values, smart meter alarms and customer calls (recent hours only). | Yes |
| `app` | 7 | Working state: live snapshots and the engine's status, cache revisions, crew stop order, planning exceptions, crew moves and planned minutes, and notice runs. | No |
| `media` | 1 | Photo bytes from the field and contractor apps. | No (the metadata in `atlas` and `rm` is) |

The DDL is in `serving/lakebase_*.sql`; the live streams' tables are made from their specs in `generator/records.py`. The Lakebase step
of every deploy runs it, with every table and column commented. The list of synced gold tables is in `serving/tables*.py` (`SERVING`,
with each table's primary key). A synced table no longer in the list is removed on the next deploy.

## Unity Catalog (the lakehouse)

| Schema | What it holds |
|---|---|
| `<schema>` | The medallion: 77 bronze tables (among them the drawings as the document parser read them, written by the setup job), 79 silver and 88 gold; four ML score tables (`ml_*`); the fusion tables (`fus_*`: links, review cases, drawing checks, designations read from the drawings and the run summary), created by the setup job and filled by the fusion job; `ref_label`, the reference table that turns every code into the words shown on screen; `share_historian_archive`, a year of 15-minute historian values in the shape a historian publishes over Delta Sharing; the `landing` and `feeds` volumes; and two registered models. |
| `<schema>_serving` | The Unity Catalog side of the synced tables. |
| `<schema>_lb_atlas`, `_lb_rm`, `_lb_live` | The change data feed's history tables (`lb_<table>_history`), one per Lakebase table. Created only when the feed is set up. |

### The sources (generator and feeds)

The setup job builds a deterministic network from `config/atlas.json`: areas, zone substations, feeders, transformers, poles, spans,
meters and customers over real NSW geography. It then writes each source system in its own native format into the `landing` volume:

| Source system | Format |
|---|---|
| GIS | A GeoPackage with WKB geometry in GDA2020. |
| SAP Plant Maintenance | Equipment, notifications and orders as ODQ delta extracts, with change modes. |
| Network connectivity model | CIM XML, one file per zone substation. |
| ADMS | Outages and open outages as JSON Lines. |
| Metering | NEM12 interval files and meter voltage. |
| Market and CRM | NMI standing data, the life support register, critical sites and contact preferences. |
| Distributed energy | The DER register and public charging sites. |
| Asset surveys | LiDAR span clearances by campaign, and drone patrol detections (COCO). |
| Workforce and works | Crews, skills, tickets, leave, training, depots, vehicles, enterprise agreement rules, safety events and work orders. |
| New connections | Connection cases and their stage events. |
| Engineering: SAP PM master data | The substation plant and its components (EQUI change file 2), installation and hierarchy (EQUZ), functional locations (IFLOT), classification (AUSP), plant orders, notifications and maintenance plan calls. |
| Engineering: documents (ProjectWise) | The document register, single line diagrams (PDF, PNG rendition and CAD attribute extract, current and superseded), P&IDs (DEXPI XML and PDF), datasheets, standards, lessons, survey and study reports. |
| Engineering: OT and condition | IEC 61850 substation configuration (.scd), oil laboratory results (LIMS), thermography survey register with infrared and visible images, site and drone pictures with their register. |
| Engineering: other systems | Safety incidents and lessons (HSE), fixed assets (SAP FI-AA), stores, the property register, environment and approvals constraints with GIS features, PowerFactory study results and protection settings. |
| The national grid | The transmission networks beyond our own (Geoscience Australia style GeoJSON layers: substations and converter stations, lines, major power stations), AEMO's regions and interconnectors, our transmission connection point register (TNI, marginal loss factor, agreed maximum demand) and each transmission company's easement vegetation survey. Modelled from public information: real names, voltages and topology; approximate locations; indicative capacities. |

The setup job also pulls the public feeds once. The feeds job then pulls them into the `feeds` volume every minute while live ingestion
is on, keeping every raw payload:
- NSW RFS major incidents and fire danger ratings.
- DEA satellite hotspots over the footprint.
- The Open-Meteo four-day forecast on a grid.

### The pipeline

One serverless Lakeflow pipeline (`pipelines/*.py`) builds everything:

- **Bronze** ingests each source as it landed, with Auto Loader for the streaming drops. It also ingests two of the live streams (smart
  meter alarms and customer calls) from the change data feed's history; the app reads the SCADA values live from Lakebase.
- **Silver** types, cleans and conforms each source:
  - SAP extracts are applied with automatic change data capture.
  - GIS features become a connected network.
  - The app's own records become current-state tables (`slv_app_*`) from their change history.
- **Gold** builds the marts the app, the models and Genie read:
  - Asset and network state, the feeder trace, reliability and outages, and the historian's hourly and daily roll-ups.
  - Vegetation risk, fire exposure, defects and works.
  - Crews and field dispatch, customers, notices and new connections.
  - Planning (zone demand, constraints, interventions, bundles) and finance.
  - Engineering (the Asset 360 marts) and the national grid; see the two sections below.

Every gold table and column carries a comment.

### Engineering and fusion (Asset 360)

`pipelines/engineering.py` lands every engineering source in bronze, and silver conforms it: one row per equipment with its keys in
every system (SAP equipment number, functional location, superior equipment, pre-2015 tag, ADMS designation, serial number), and every
record typed but still carrying the free text its source wrote (a lab's client reference, a thermographer's component note). The
setup job's parse task reads every drawing rendition with `ai_parse_document` (title blocks, labels, tags), and the CAD extract gives
the exact position of every symbol.

The fusion job (`ops/engineering.py fuse`) then links each record to its equipment in three ways:
- **By key:** an id both systems hold.
- **By rule:** a pattern in the text, such as a site and an operating designation.
- **By agent:** for the rest, two agents on Foundation Model APIs, each answering with the equipment, a confidence and why (a JSON
  reply). The drawing agent handles drawing symbols without an equipment number: a drafting slip, or a device drawn but no longer there.
  The records agent handles a mistyped serial, a finance asset without an equipment number, or an incident described only by its
  location.

Confident links are made; the rest go to a review queue in the app, whose decisions are kept in Lakebase. Every link is checked against
the generator's ground truth for the fusion summary. Gold (`gld_eng_*`) joins the links back to the records: the equipment register
with condition, work, finance and risk; every record per equipment; documents and drawing hotspots; P&ID items; sites; and the
fusion's summary and queue.

Drawings, P&IDs and pictures stay as files on the `landing` volume; the app streams them through a read-only volume resource.

### The national grid (the zoom out)

`pipelines/grid.py` lands the grid sources in bronze; silver makes one row per node (substation, converter station or power station)
with its market region, and one row per line with both ends resolved to nodes by name (the national layers carry the end substations'
names, not keys). Gold (`gld_grid_*`) serves the nodes (our four bulk supply points marked, with their connection points), the lines
(with the interconnector each is part of and the bulk supply point it supplies), the regions, the interconnectors, our connection
points and the easement vegetation by section. `gld_veg_hex` rolls the LiDAR bays up on H3 cells at resolutions 5 to 8
(`h3_longlatash3`), so the vegetation zoom out can colour the network at any scale. The app's `grid.py` resolves any asset to its supply
path (premises, distribution substation, feeder, zone substation, sub-transmission, transmission substation, 132 kV, bulk supply point,
330 kV, the state grid, the regions) and to the zoom levels it passes through, each widening the one before.

On the front end, `zoom.js` draws the zoom out:
- **The hand-over.** The 3D and LiDAR views hand over through their own haze: the view closes into its fog until it is all haze, and
  `fog.js` lays an even layer of the same haze over the map as it comes out, in the colour the 3D view puts on the screen (read from the
  frame itself).
- **Lines that are easy to pick.** `spanlines.js` draws the vegetation spans and the easement sections: every tier at one width, each
  line blending into its neighbours' colours where they meet, and a click or hover taking the nearest line within a few pixels, so a thin
  line never has to be hit exactly.
- **Every node in 3D.** Every node of the national grid opens in 3D too (`scene.py` `grid_node`): another company's substation or
  converter station as its yard at its own voltage, and a power station built from simple shapes by its fuel (`buildPlant` in
  `scene3d.js`: gas units and stacks, a coal station's boilers, chimney and cooling towers, a hydro dam and powerhouse, wind turbines
  with turning rotors, solar rows, battery containers), each with its switchyard and a zoom out that starts from it.
- **Back where you came from.** Picking on the map the view it was opened from (a feeder's street, whose map is centred on its
  distribution substation) lands back in that view rather than asking for the address the page is already at, which would open nothing.
  The drone comes down onto the site's opening view, and a scroll or pinch over a clickable label is passed on to the view, so it zooms
  (and hands over) as it does anywhere else.
- **Guards.** The 3D view is never left stuck: a view paused for a map that has gone comes back down into its site; a haze left over a
  view lifts; a drawing loop that has stopped starts again; and a step of a frame that throws (an animation, the lineworker) is let go so
  the frame still draws. Each guard that acts writes a fault report to the app's log.

### The models

The ML job (`ml/train_score.py`) trains and registers two models in Unity Catalog with MLflow, then scores them:
- **Storm impact:** feeder-day faults, customers interrupted and crew-hours, with a P10 to P90 range.
- **Span fault risk:** the chance a span faults in the year.

It also forecasts zone load with AI Functions (`ai_forecast`), with a seasonal baseline when `ai_forecast` is not available. The scores
land in `ml_*` tables, which the pipeline's planning marts and the app read.

## The jobs

| Job | When it runs | What it does |
|---|---|---|
| setup | By the deploy (first time, or `--rebuild`) | Generates the network, the source files and the history; the engineering sources, drawings and pictures; the national grid files; pulls the public feeds once; then parses every drawing (`ai_parse_document`). |
| fusion | By the deploy, after the ML job | Links every engineering record to its equipment: keys, rules, then the two Foundation Model agents; raises the review queue. |
| public feeds | When live ingestion is switched on in the app | Pulls the public feeds every minute for 55 minutes. |
| ML | By the deploy | Trains, registers and scores the models. |
| live | When live ingestion is switched on (it switches off after 60 minutes) | The live engine: emits SCADA, meter and call events, plays the storyline, trips feeders and runs the situation detector. |
| serving | By every deploy | Lakebase setup (DDL, grants, change data feed), the gold sync into Lakebase, and the Genie spaces. |
| medallion (pipeline) | By the deploy | Bronze, silver and gold. |

All of them run on serverless compute and are defined in `databricks.yml`.

## The live engine and alerts

The live engine (`ops/live.py`) runs as a time-boxed job while live ingestion is on:
- **Every tick** it writes the latest state into Lakebase: feeder and zone loads, crew positions and live outages.
- **Every raw record** goes into the `live` schema: SCADA values, smart meter alarms and customer calls.
- **Every 13 minutes** it trips a feeder on its own.
- **When it is switched off**, it writes what it holds and stops.

The situation detector (`ops/detector.py`) reads gold, the ML scores, the live feeds and Lakebase, and raises alerts (situations in the
code) for:
- Fires and hotspots near the network.
- Strong wind forecasts.
- Transformer gas and loading.
- Minimum system load.
- Vegetation readiness.
- Drone-detected defects.
- Meter records against the wrong transformer.
- Crew fatigue.

Trips raise their own alert as they happen, and a crew overdue on an emergency job raises one too (`app/overdue.py`). Each alert type
has its own detail view in `app/situations.py`.

## Genie

The serving job creates (or updates) two Genie spaces (a space holds at most 50 tables):
- `Asset Atlas, Electricity (<name>)`: 50 tables (gold, the ML scores, `ref_label`, the live and app silver tables, and the engineering
  register and records), with instructions and example questions. The Genie button opens it.
- `Asset Atlas, Electricity (<name>): engineering`: the engineering marts, the network context they need and the national grid marts
  (30 tables), with its own instructions and questions. The Asset 360 window's Ask Genie button opens it.

It grants the app's service principal access to both. The tables built from the app's own records are filled only when the change data
feed is set up.

## Round trip of a decision

When a controller accepts a recommendation, the app writes the decision to `atlas.recommendation` and the audit log in Lakebase. The
screen shows it at once. The change data feed then carries the change to `<schema>_lb_atlas.lb_recommendation_history` shortly after.
On its next run, the pipeline turns it into `slv_app_recommendation` and the `gld_situation_decision` mart, which Genie can answer
questions about.
