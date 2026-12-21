"""Routes for the Asset 360 window, the Asset Summary of any asset, the source drawings and files, the fusion review queue and the P&ID
merge (engineering.py, asset_summary.py). Mounted by
main.py with app.include_router(routes_engineering.router). A deployment built before the engineering marts existed answers 409 with how
to add them (deploy with --rebuild)."""
import core
from fastapi import APIRouter, Body, Request
from fastapi.responses import JSONResponse, Response

import asset_summary as S
import engineering as G

router = APIRouter()


def _actor(req: Request):
    return core.who(req, "presenter")


def _ready(fn, *a, **k):
    try:
        out = fn(*a, **k)
    except G.NotReady:
        return JSONResponse(status_code=409, content=dict(error="not_ready", detail="The engineering records are not in this deployment yet. "
                                                                                    "Deploy again with --rebuild to add them."))
    return JSONResponse(status_code=404, content=dict(error="not_found", detail="Not in the engineering register.")) if out is None else out


@router.get("/api/a360/{eid}")
def a360(eid: str):
    """The asset (or site): where it sits, what is on record per panel, the key insights and the sources."""
    return _ready(G.summary, eid)


@router.get("/api/a360/{eid}/records")
def a360_records(eid: str, types: str = "", children: bool = True):
    """One panel's records, the reviewers' fusion decisions applied (types: comma separated record types)."""
    return _ready(lambda: dict(records=G.records(eid, [t for t in types.split(",") if t], children)))


@router.get("/api/a360/{eid}/diagram")
def a360_diagram(eid: str):
    """The live single line diagram around the asset, and its source drawing."""
    return _ready(G.diagram, eid)


@router.get("/api/a360/{eid}/drawings")
def a360_drawings(eid: str):
    """The drawings the item is on, the most particular first (a transformer's P&ID, then the single line diagram; a component's P&ID)."""
    return _ready(lambda: dict(drawings=G.drawings(eid)))


@router.get("/api/a360/{eid}/documents")
def a360_documents(eid: str):
    return _ready(lambda: dict(documents=G.documents(eid)))


@router.get("/api/a360/{eid}/site")
def a360_site(eid: str):
    return _ready(G.site_view, eid)


@router.get("/api/a360/{eid}/isolation")
def a360_isolation(eid: str):
    return _ready(lambda: dict(points=G.isolation_points(eid)))


@router.post("/api/asset/{aid}/summary")
def asset_summary(aid: str, req: Request, body: dict = Body(default={})):
    """Asset Summary for any asset the drawer opens (Foundation Model, from the drawer's records and the fused engineering records); the
    latest one unless refresh is set."""
    out = S.summary(aid, _actor(req), bool((body or {}).get("refresh")))
    return out or JSONResponse(status_code=404, content=dict(error="not_found", detail="No register holds this asset."))


@router.post("/api/a360/{eid}/job-package")
def a360_job(eid: str, req: Request):
    """A draft job package (Foundation Model): scope, isolation, permits, safety and lessons, crew, vehicles, materials and schedule."""
    return _ready(G.job_package, eid, _actor(req))


@router.get("/api/doc/{docno}/{rev}")
def doc(docno: str, rev: str):
    """A drawing or document: its register entry, hotspots (CAD extract) and the drawing agent's checks against the register."""
    return _ready(G.document, docno, rev)


@router.get("/api/file")
def volume_file(path: str):
    """A drawing, document or picture from the landing volume (read only)."""
    data, ctype = G.file(path)
    return Response(content=data, media_type=ctype, headers={"Cache-Control": "private, max-age=86400"})


@router.get("/api/fusion/summary")
def fusion_summary():
    return _ready(G.fusion_summary)


@router.get("/api/fusion/drawing-checks")
def fusion_drawing_checks():
    return _ready(lambda: dict(checks=G.drawing_checks()))


@router.get("/api/fusion/cases")
def fusion_cases(source: str = None, state: str = "open", equipment_id: str = None):
    return _ready(lambda: dict(cases=G.cases(source, state, equipment_id)))


@router.post("/api/fusion/cases/{case_id}")
def fusion_decide(case_id: str, req: Request, body: dict = Body(...)):
    """A reviewer's decision on a case: accept the proposal, relink to another candidate, or reject."""
    return G.decide(case_id, body.get("decision"), body.get("equipment_id"), body.get("note"), _actor(req))


@router.post("/api/fusion/cases/{case_id}/fuse")
def fusion_fuse(case_id: str, req: Request):
    """On-demand fusion: the agent looks at one case again now."""
    return G.fuse_now(case_id, _actor(req))


@router.get("/api/pid/for/{eid}")
def pid_for(eid: str):
    """The P&IDs on the volume for an asset (its own) or a site (its transformers' and the site's fire and oil containment)."""
    return _ready(lambda: dict(pids=G.pid_list(eid)))


@router.post("/api/pid/merge")
def pid_merge(req: Request, body: dict = Body(...)):
    """Load a P&ID from the volume and merge it onto the asset's 3D model: what merged, and what needs placing by hand."""
    return G.pid_merge(body.get("document_number"), body.get("revision"), body.get("equipment_id"), body.get("scene"), _actor(req))


@router.get("/api/pid/merge/{merge_id}")
def pid_get(merge_id: str):
    m = G.pid_get(merge_id)
    return m or JSONResponse(status_code=404, content=dict(error="not_found"))


@router.post("/api/pid/merge/{merge_id}/item")
def pid_item(merge_id: str, req: Request, body: dict = Body(...)):
    """Place an item on the model by hand, set it aside as not modelled, or open it again."""
    return G.pid_item(merge_id, body.get("tag"), body.get("status"), body.get("anchor"), body.get("frame"), body.get("note"), _actor(req))
