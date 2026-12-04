from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.core.selection_db import RevisionConflict, SelectionDatabaseError
from app.schemas.common import APIResponse
from app.services.selection_trash import SelectionTrash, TrashError

router = APIRouter()
Kind = Literal["opportunities", "candidates"]


class RevisionBody(BaseModel):
    revision: int = Field(ge=1)


class EmptyBody(BaseModel):
    token: str = Field(pattern=r"^[a-f0-9]{64}$")


def _execute(operation, *args, **kwargs):
    try:
        return operation(*args, **kwargs)
    except TrashError as exc:
        raise HTTPException(exc.status, detail={"code": exc.code, "message": str(exc)}) from exc
    except RevisionConflict as exc:
        raise HTTPException(409, detail={"code": "REVISION_CONFLICT", "message": "资料有更新，请刷新后重试"}) from exc
    except SelectionDatabaseError as exc:
        raise HTTPException(503, detail={"code": "TRASH_UNAVAILABLE", "message": "回收站暂时不可用"}) from exc


@router.get("")
def list_trash():
    return APIResponse(data=_execute(SelectionTrash().list), source="real")


@router.post("/empty")
def empty_trash(body: EmptyBody):
    count = _execute(SelectionTrash().empty, body.token)
    return APIResponse(data={"deleted": count}, source="manual")


@router.post("/{kind}/{identity}/move")
def move_to_trash(kind: Kind, identity: str, body: RevisionBody):
    _execute(SelectionTrash().move, kind, identity, body.revision)
    return APIResponse(data={"id": identity}, source="manual")


@router.post("/{kind}/{identity}/restore")
def restore_record(kind: Kind, identity: str, body: RevisionBody):
    _execute(SelectionTrash().move, kind, identity, body.revision, restore=True)
    return APIResponse(data={"id": identity}, source="manual")
