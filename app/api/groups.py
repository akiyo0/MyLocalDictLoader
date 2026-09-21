from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel, Field

from ..i18n import ApiError
from .deps import Svc

router = APIRouter()


class GroupBody(BaseModel):
    name: str = Field(max_length=200)
    dicts: list[str] = Field(default=[], max_length=1000)


def _name(body: GroupBody) -> str:
    name = body.name.strip()[:40]
    if not name:
        raise ApiError(400, "group_name_required")
    return name


@router.get("/api/groups")
def get_groups(svc: Svc):
    return svc.store.groups()


@router.post("/api/groups")
def create_group(body: GroupBody, svc: Svc):
    return {"id": svc.store.save_group(None, _name(body), body.dicts)}


@router.put("/api/groups/{gid}")
def update_group(gid: int, body: GroupBody, svc: Svc):
    svc.store.save_group(gid, _name(body), body.dicts)
    return {"id": gid}


@router.delete("/api/groups/{gid}")
def delete_group(gid: int, svc: Svc):
    svc.store.delete_group(gid)
    return {"ok": True}


class IdList(BaseModel):
    ids: list[int] = Field(max_length=1000)


@router.put("/api/groups-order")
def reorder_groups(body: IdList, svc: Svc):
    svc.store.reorder_groups(body.ids)
    return {"ok": True}
