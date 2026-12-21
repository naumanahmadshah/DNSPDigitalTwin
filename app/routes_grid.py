"""The zoom out's routes: the map layers (the national grid, the distributor's network, vegetation needed at every scale) and one asset's
way up to the national grid. main.py includes this router; the logic is in app/grid.py."""
from fastapi import APIRouter, HTTPException

import grid as G

router = APIRouter()


@router.get("/api/grid/backbone")
def grid_backbone():
    return G.backbone()


@router.get("/api/grid/network")
def grid_network():
    return G.network()


@router.get("/api/grid/vegetation")
def grid_vegetation():
    return G.vegetation()


@router.get("/api/grid/context/{kind}/{eid:path}")
def grid_context(kind: str, eid: str):
    try:
        return G.context(kind, eid)
    except G.NotFound as e:
        raise HTTPException(status_code=404, detail=f"Nothing on the network has the id {e}.")
