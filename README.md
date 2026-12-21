# Asset Atlas, Electricity Distribution

A digital twin of an electricity distribution network, built entirely on Databricks. It follows a fictional distributor over real
New South Wales geography, from bulk supply points and zone substations down to feeders, poles, meters and customers, and out to the
national grid it connects to. It lets control room, field, vegetation, asset, customer and planning teams work from one governed copy
of the network and its data.

Everything you see comes from one deployment. It is a Databricks App backed by Lakebase Postgres, a Lakeflow pipeline
(bronze, silver, gold), MLflow models, Foundation Model agents, Genie spaces and live public feeds. All of it is installed with a single
command.

![Command Centre](docs/images/command-centre.jpg)

## What it shows

| Screen | What you can do there |
|---|---|
| **Command Centre** | See customers off supply, reliability against target, revenue at risk and the state of each stage of the network, from bulk supply to customers. |
| **Alerts** | Work through alerts raised by the live engine (outages, fires, wind, transformer gas, crew fatigue and more), each with its impact and recommended actions. |
| **Operations** | Five tabs: restoration and switching, the network (map and 3D site views of every site), field staff management, vegetation management (with a LiDAR point cloud of every span) and asset management. |
| **Customers** | Follow new connection applications through their stages, look up any existing customer, how their premises is supplied and the calls they made, and plan, draft and release customer notices. |
| **Plan and Invest** | Draft a network investment programme with AI help (demand forecast, constraints, options, bundles), release the near-term works to the field, and follow financial performance against budget. |
| **Field app** | A phone app for crews: their day's stops, field reports and asset photos (`/field`). |
| **Contractor app** | A phone app for vegetation contractors: their bays, cut photos and exceptions, working offline (`/contractor`). |
| **Asset 360** | Open any substation, transformer, breaker, recloser or switch for its engineering view, one level at a time: a site opens on its switchyard, a piece of plant on its own bay with its components around it, and a component on its details. Each level shows only its own panels: the live single line diagram, the issued drawings it is on (single line diagrams and P&IDs, with clickable hotspots), details (register, pictures, documents and sources), condition (oil laboratory and thermography with infrared images), work and faults, safety and lessons, the site, finance and risk, protection settings and a draft job package. Breadcrumbs lead back up, ringing the item you came from. |
| **Zoom out** | Go from any asset up to the national grid, one level at a time. Zoom out past the furthest 3D view (a pinch, a scroll, a wheel or Zoom out) and the view closes into its own haze; the map of the network that supplies it comes out of the same haze. The levels run from the street and its feeder through the zone substation, the sub-transmission and the bulk supply point, to Transgrid's 330 kV network, the state's grid and the NEM regions. The supply path glows with current flowing to the asset, and each level says how the asset connects there. Pick any site on the map, including another company's substation or a power station (drawn in 3D by its fuel), and the camera comes down into its 3D view like a drone. The vegetation view does the same from a LiDAR span: spans, then H3 cells, then the transmission easements, coloured by the share of spans needing cutting. It opens from every asset drawer (Where it connects), Asset 360, the Network screen and Vegetation. |
| **Asset Summary** | Beside Asset 360 in every asset's drawer: the AI's summary of everything on record about the asset, read in seconds: two sentences, at most three key points and one next step. It is kept while the asset's records are unchanged and written again when they change. |
| **Data fusion** | See how every engineering record (laboratory, thermography, safety, finance, drawings, P&IDs, pictures) was linked to its equipment: by key, by rule, or by the two Foundation Model agents, with a review queue for what they were unsure of (Asset management). |
| **Merge a P&ID** | In a substation's 3D view, load a P&ID (DEXPI) from the volume onto the transformer model: what merged by itself is tagged, and the rest can be placed by hand. |
| **Genie** | Ask questions of the gold layer in plain English, from the button at the top right. |
| **Behind the scenes** | Hover over (or tap) the question mark at the top right of any screen to see the data path behind it, from the source systems to the API calls it just made. |

<p>
<img src="docs/images/3d-site-view.jpg" width="49%" alt="3D site view of a zone substation">
<img src="docs/images/lidar-view.jpg" width="49%" alt="LiDAR view of a span, coloured by clearance to vegetation">
<img src="docs/images/zoom-out.jpg" width="49%" alt="Zoom out: the supply path from a zone substation through the transmission network">
<img src="docs/images/zoom-out-vegetation.jpg" width="49%" alt="Vegetation zoom out: H3 cells coloured by the share of spans needing cutting">
</p>

<p>
<img src="docs/images/power-station-coal.jpg" width="49%" alt="A coal-fired power station in 3D, reached from the national grid">
<img src="docs/images/power-station-hydro.jpg" width="49%" alt="A hydro power station in 3D: dam, penstocks and powerhouse">
<img src="docs/images/network.jpg" width="49%" alt="Network: zone substation transformers with live readings">
<img src="docs/images/operations.jpg" width="49%" alt="Restoration and switching">
</p>

<p>
<img src="docs/images/vegetation.jpg" width="49%" alt="Vegetation management">
<img src="docs/images/alerts.jpg" width="49%" alt="Alerts">
<img src="docs/images/field-staff.jpg" width="49%" alt="Field staff management">
<img src="docs/images/customers.jpg" width="49%" alt="Customers">
</p>

<p>
<img src="docs/images/plan-and-invest.jpg" width="49%" alt="Plan and invest">
<img src="docs/images/data-fusion.jpg" width="49%" alt="Data fusion: every record linked by key, rule or the Foundation Model agents">
<img src="docs/images/asset-360-diagram.jpg" width="49%" alt="Asset 360: the live single line diagram of a zone substation">
<img src="docs/images/asset-360-drawing.jpg" width="49%" alt="Asset 360: an issued drawing with clickable hotspots">
</p>

<p>
<img src="docs/images/asset-360-condition.jpg" width="49%" alt="Asset 360: condition, with the historian trend and the dissolved gas analysis">
<img src="docs/images/asset-summary.jpg" width="49%" alt="Asset Summary: two sentences, three key points and one next step">
</p>

## How it fits together

```mermaid
flowchart LR
  subgraph Sources["Simulated and public sources"]
    G["Generator: GIS, SAP PM, ADMS,<br>metering, CRM, workforce, LiDAR,<br>the national grid"]
    EN["Engineering sources: ProjectWise drawings,<br>DEXPI P&IDs, IEC 61850, LIMS, thermography,<br>drone, HSE, FI-AA, protection, studies"]
    F["Public feeds: NSW RFS,<br>DEA Hotspots, Open-Meteo"]
  end
  subgraph Lakehouse["Lakehouse (Unity Catalog)"]
    V["Landing volumes"]
    P["Lakeflow pipeline<br>bronze, silver, gold"]
    M["ML models<br>(MLflow, UC)"]
  end
  subgraph Serving["Operational serving"]
    L["Lakebase Postgres<br>synced gold and app records"]
    E["Live engine<br>(emitter and detector)"]
  end
  subgraph Users["People"]
    A["Databricks App<br>(control room, field, contractor)"]
    Q["Genie spaces"]
  end
  G --> V --> P
  F --> V
  EN --> V
  P -- "fusion: keys, rules,<br>FMAPI agents" --> P
  P --> M --> P
  P -- synced tables --> L
  E --> L
  L --> A
  A -- decisions and field records --> L
  L -- change data feed --> P
  P --> Q --> A
```

The app reads and writes only Lakebase: gold tables are synced into it, and the app's own records (alerts, decisions, field work,
vegetation, notices) live there. Lakebase's change data feed copies those records back into the lakehouse, where the pipeline and Genie
read them. Drawings, P&IDs and pictures stay as files on the landing volume; the app streams them through a read-only volume resource.
See [the architecture guide](docs/architecture.md) for each component; the app's page "How each source would be ingested" (linked from
Behind the scenes) describes the production path of every source.

## Deploy it

You need the [Databricks CLI](https://docs.databricks.com/aws/en/dev-tools/cli/install) (0.283 or later; tested with 1.18) and python3
on your machine. The workspace needs Unity Catalog, serverless compute, Databricks Apps, Lakebase and the Foundation Model API. It is
built and tested on Databricks on AWS.

```bash
./deploy.sh --host https://<workspace-url> --catalog <catalog> [--schema <schema>]
```

- The first deploy builds everything from scratch in about 45 minutes and prints the app's address at the end.
- `--schema` defaults to `atlas_electricity`. The catalog and schemas are created if they do not exist.
- The deploy picks the newest Claude models the workspace can use and fixes them in the app's configuration.
- Running the same command again redeploys the code in about 5 to 10 minutes.

The [deployment guide](docs/deployment.md) covers every option, what each step does, and what to do when a workspace refuses something.

## Remove it

```bash
./cleanup.sh --host https://<workspace-url> --catalog <catalog> [--schema <schema>]
```

It removes everything the deploy created for that deployment and nothing else. It asks you to type the deployment name first.

## Test it

```bash
python3 tests/e2e.py --app https://<app-url> --profile <cli-profile> --keep-going
```

172 end-to-end checks against a running deployment, grouped by screen (`--only network,vegetation` runs a few groups). The records the
checks write are removed when the run ends. See [the development guide](docs/development.md).

## Repository layout

| Folder | What it holds |
|---|---|
| `app/` | The Databricks App: FastAPI back end (`*.py`, `rm/`) and the vanilla JavaScript front end (`static/`). |
| `pipelines/` | The Lakeflow pipeline: bronze, silver and gold, with the customer, planning, vegetation, finance, engineering (Asset 360) and national grid marts. |
| `generator/` | The synthetic network and its source systems, written in each system's native format, with its reference geography (`ref/`); the substation plant, its engineering records, drawings, P&IDs and pictures (`plant*.py`, `drawings.py`, `evidence.py`, `run_engineering.py`, the image library in `media/`); and the national grid beyond the network (`grid_ref.py`, `grid.py`, `run_grid.py`). |
| `serving/` | Lakebase DDL, the list of gold tables synced into Lakebase, and the Genie space builder. |
| `ops/` | Lakebase setup and sync, the live engine (emitter, storyline and situation detector), and the engineering jobs (drawing parsing and the fusion with its agents). |
| `ml/` | Model training, registration and scoring. |
| `feeds/` | The public feed puller. |
| `config/` | The network configuration and the weather history the generator and models use. |
| `tests/` | The end-to-end test suite. |
| `tools/` | The phone demo relay, the reference geography builder and the image library renderer (`render_evidence.mjs`), local only, not deployed. |
| `docs/` | The deployment, architecture and development guides, and the screenshots. |
| `deploy.sh`, `cleanup.sh`, `deploy_lib.sh`, `databricks.yml` | The one-command deploy and cleanup, and the Databricks Asset Bundle they drive. |

## Data and attributions

- **The network, customers and operations are synthetic.** The distributor is fictional; any resemblance to a real network is
  coincidental.
- **The national grid** beyond the distributor is modelled from public information: the AEMO Integrated System Plan maps, the
  transmission companies' annual planning reports and Geoscience Australia's national electricity infrastructure layers. Names,
  voltages, operators and topology follow the real networks; locations are approximate and capacities indicative.
- **Live public feeds:**
  - [NSW Rural Fire Service](https://www.rfs.nsw.gov.au/news-and-media/stay-up-to-date/feeds) major incidents and fire danger ratings.
  - [Digital Earth Australia Hotspots](https://hotspots.dea.ga.gov.au/).
  - [Open-Meteo](https://open-meteo.com/) forecasts and historical weather (CC BY 4.0).
- **Maps:** tiles from [OpenStreetMap](https://www.openstreetmap.org/copyright) contributors. The field app draws crew routes with the
  public [OSRM](https://project-osrm.org/) demo router, sending it the stops' coordinates.
- **Reference geography:**
  - Addresses use the [Australian postcodes dataset](https://github.com/matthewproctor/australianpostcodes), built from Australia Post
    and ABS data.
  - Elevation uses the [AWS terrain tiles](https://registry.opendata.aws/terrain-tiles/).
- **Open-source libraries**, kept in `app/static/vendor/` or loaded as named:
  - [Three.js](https://threejs.org/) (MIT) for the 3D views.
  - [Leaflet](https://leafletjs.com/) (BSD-2-Clause) for the maps.
  - [Apache ECharts](https://echarts.apache.org/) (Apache 2.0) for the charts.
  - [Lucide](https://lucide.dev/) icons (ISC) in the phone apps.
  - The [Inter](https://fonts.google.com/specimen/Inter) and [Space Grotesk](https://fonts.google.com/specimen/Space+Grotesk) fonts
    (SIL Open Font License), from Google Fonts.
- **3D models and icons** were generated for this project with [Meshy](https://www.meshy.ai/).

## Documentation

- [Deployment guide](docs/deployment.md): prerequisites, options, the steps, model selection, removal and troubleshooting.
- [Architecture guide](docs/architecture.md): the components, the data flow, the Lakebase and Unity Catalog schemas, and the jobs.
- [Development guide](docs/development.md): running the tests, how the code is organised, the conventions to keep, and reading the
  browser's fault reports.
