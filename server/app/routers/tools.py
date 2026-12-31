from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.workspace import check_tenant_access
from app.database import get_session

from app.tools.registry import TOOL_SCHEMAS, UnknownToolError, dispatch

router = APIRouter()


@router.get("")
async def list_tools():
    return {"tools": TOOL_SCHEMAS}


class ToolCallRequest(BaseModel):
    args: dict[str, Any] = {}


@router.post("/{tool_name}")
async def call_tool(
    tool_name: str,
    payload: ToolCallRequest,
    session: AsyncSession = Depends(get_session),
    authorization: Optional[str] = Header(default=None),
):
    # read_file stays open: guests in a call open the cited code with it, and
    # they only learn a repo's id from an answer given in that call.
    if tool_name != "read_file":
        await check_tenant_access(
            session, authorization, payload.args.get("workspace_id"), payload.args.get("repo_id")
        )
    try:
        return await dispatch(tool_name, payload.args)
    except UnknownToolError:
        raise HTTPException(status_code=404, detail=f"unknown tool '{tool_name}'")
    except TypeError as exc:
        raise HTTPException(status_code=422, detail=f"bad arguments for '{tool_name}': {exc}")
