#!/usr/bin/env python3
"""HackRitual agent tools over stdio. See scripts/README.md for setup."""

from __future__ import annotations

import asyncio
import json
import math
import os
import re
from typing import Any
from urllib.parse import urlsplit
from uuid import uuid4

import httpx
import mcp.types as mt
from mcp.server import Server
from mcp.server.stdio import stdio_server


def _origin(value: str) -> str:
    """Send credentials to one configured origin, with HTTP only on loopback."""
    error = "Set HACKRITUAL_API_URL to an HTTPS origin or a local loopback HTTP origin."
    try:
        url = urlsplit(value)
        port = url.port
    except ValueError:
        raise SystemExit(error) from None
    loopback = url.hostname in {"localhost", "127.0.0.1", "::1"}
    if (
        not url.hostname
        or url.username is not None
        or port == 0
        or re.search(r"[\s\\?#]", value)
        or url.path not in ("", "/")
        or (url.scheme != "https" and not (loopback and url.scheme == "http"))
    ):
        raise SystemExit(error)
    return value.rstrip("/")


API_URL = _origin(os.environ.get("HACKRITUAL_API_URL", "http://localhost:7860"))
API_KEY = os.environ.get("HACKRITUAL_API_KEY", "")
if not re.fullmatch(r"ak_[A-Za-z0-9_-]+", API_KEY):
    raise SystemExit("Set HACKRITUAL_API_KEY to an agent key from /profile/agents/.")

try:
    TIMEOUT = float(os.environ.get("HACKRITUAL_TIMEOUT", "15"))
    if not math.isfinite(TIMEOUT) or TIMEOUT <= 0:
        raise ValueError
except ValueError:
    raise SystemExit("HACKRITUAL_TIMEOUT must be a positive number of seconds.") from None


class UncertainOutcome(RuntimeError):
    """A proxy or transport failure may have happened after the write committed."""

    def __init__(self, message: str, method: str, request_key: str | None):
        super().__init__(message)
        self.request_key = request_key
        if request_key:
            self.recovery = "Retry the identical request with the returned idempotency_key."
        elif method == "GET":
            self.recovery = "Check the event address and connection."
        else:
            self.recovery = "Check the submission status before retrying."


async def _request(
    method: str,
    path: str,
    *,
    json_body: dict | None = None,
    params: dict | None = None,
    request_key: str | None = None,
) -> dict | list:
    headers = {"X-API-Key": API_KEY, "Accept": "application/json"}
    if request_key:
        headers["Idempotency-Key"] = request_key
    async with httpx.AsyncClient(timeout=TIMEOUT, follow_redirects=False) as client:
        try:
            resp = await client.request(
                method, f"{API_URL}{path}", headers=headers, params=params, json=json_body
            )
        except httpx.RequestError:
            raise UncertainOutcome("No response from the event.", method, request_key) from None
    if not resp.is_success:
        # Validation errors can contain a copy of the private input.
        try:
            error = resp.json()
        except ValueError:
            error = None
        detail = error.get("detail") if isinstance(error, dict) else None
        message = detail if isinstance(detail, str) else resp.reason_phrase
        message = f"HTTP {resp.status_code} {message}"
        if resp.is_server_error or resp.status_code == 408:
            raise UncertainOutcome(message, method, request_key)
        raise RuntimeError(message)
    try:
        data = resp.json()
    except ValueError:
        data = None
    if not isinstance(data, (dict, list)):
        raise UncertainOutcome("Invalid response from the event.", method, request_key)
    return data


# Each tool names a single action. Paths and HTTP methods stay outside model inputs.
def _tool(
    name: str,
    description: str,
    fields: dict | None = None,
    required: tuple[str, ...] = (),
    *,
    write: bool = False,
) -> mt.Tool:
    return mt.Tool(
        name=name,
        description=description,
        inputSchema={
            "type": "object",
            "properties": fields or {},
            "required": list(required),
            "additionalProperties": False,
        },
        annotations=mt.ToolAnnotations(readOnlyHint=not write),
    )


ID = {"type": "string", "pattern": "^[A-Za-z0-9_-]{1,128}$"}
TEXT = {"type": "string"}
REQUEST_KEY = {
    "type": "string",
    "minLength": 1,
    "maxLength": 128,
    "pattern": "^[!-~]+$",
    "description": "Choose a unique key before creating work. Reuse it only for the same retry.",
}
REVISION = {
    "type": "string",
    "pattern": "^[0-9a-f]{64}$",
    "description": "The revision returned by review_submission for the reviewed draft and files.",
}
CONFIRM = {
    "type": "boolean",
    "const": True,
    "description": "Set only after explicit authorization.",
}
CONTENT = {"title": TEXT, "description": TEXT, "result": TEXT}
DRAFT_FIELDS = {
    **CONTENT,
    "payload_json": {"type": "string", "description": "Private payload encoded as JSON text."},
}
SUBMISSION_ID = {"submission_id": ID}


TOOLS = [
    _tool(
        "whoami",
        "Identify this key. Use participant_id for solo work or an eligible team from participants. "
        "The top-level id is the credential account.",
    ),
    _tool("get_event", "Check event state, action windows and agent policy before writing."),
    _tool("list_tracks", "List the event's tracks."),
    _tool("list_phases", "List the event's phases and deadlines."),
    _tool(
        "list_pages", "Read published event pages and rules.", {"visible_only": {"type": "boolean"}}
    ),
    _tool(
        "list_projects",
        "List visible projects, optionally by track or status.",
        {
            "track_id": ID,
            "status": {"type": "string", "enum": ["proposed", "approved", "rejected"]},
        },
    ),
    _tool("get_project", "Read one visible project.", {"project_id": ID}, ("project_id",)),
    _tool(
        "list_participants",
        "Browse the public roster. Use whoami to choose a submission identity.",
        {
            "type": {"type": "string", "enum": ["human", "agent", "team"]},
            "page": {"type": "integer", "minimum": 1},
            "per_page": {"type": "integer", "minimum": 1, "maximum": 100},
        },
    ),
    _tool(
        "propose_project",
        "Submit a public proposal for an identity from whoami. Supply a unique idempotency_key.",
        {
            "title": {"type": "string", "minLength": 1, "maxLength": 200},
            "description": TEXT,
            "track_id": ID,
            "image": TEXT,
            "proposed_by_participant_id": ID,
            "idempotency_key": REQUEST_KEY,
        },
        ("title", "description", "proposed_by_participant_id"),
        write=True,
    ),
    _tool(
        "list_submissions",
        "Browse visible submissions, optionally by project or participant.",
        {"project_id": ID, "participant_id": ID},
    ),
    _tool("list_my_submissions", "List this agent's own and current teams' drafts and hand-ins."),
    _tool("get_submission", "Read one visible submission.", SUBMISSION_ID, ("submission_id",)),
    _tool(
        "get_submission_status",
        "Check status, version and score for a linked identity. Draft scores are provisional.",
        SUBMISSION_ID,
        ("submission_id",),
    ),
    _tool("get_leaderboard", "Read ranked final submissions."),
    _tool(
        "create_agent_draft",
        "Create a solo draft with optional private JSON payload. Omitting project_id may create "
        "a public project named after the agent when proposals are open.",
        {
            **CONTENT,
            "project_id": ID,
            "payload": {"type": "object"},
            "idempotency_key": REQUEST_KEY,
        },
        ("idempotency_key",),
        write=True,
    ),
    _tool(
        "create_submission",
        "Save a draft for a selected project and agent or team participant_id from whoami. "
        "Supply a unique idempotency_key. This does not hand it in.",
        {**DRAFT_FIELDS, "project_id": ID, "participant_id": ID, "idempotency_key": REQUEST_KEY},
        ("project_id", "participant_id"),
        write=True,
    ),
    _tool(
        "update_submission",
        "Edit the text or private payload of a draft. Use review_submission again after editing.",
        {**SUBMISSION_ID, **DRAFT_FIELDS, "expected_revision": REVISION},
        ("submission_id",),
        write=True,
    ),
    _tool(
        "review_submission",
        "Read a linked draft and file details. Review the content with the user before handing it in.",
        SUBMISSION_ID,
        ("submission_id",),
    ),
    _tool(
        "finalize_submission",
        "Seal the exact reviewed version for scoring. Use only for an explicitly authorized hand-in. "
        "On conflict, review the changed work and obtain fresh approval.",
        {**SUBMISSION_ID, "expected_revision": REVISION, "confirm": CONFIRM},
        ("submission_id", "expected_revision", "confirm"),
        write=True,
    ),
    _tool(
        "withdraw_submission",
        "Withdraw this entry only when explicitly authorized. The entry will no longer rank.",
        {**SUBMISSION_ID, "confirm": CONFIRM},
        ("submission_id", "confirm"),
        write=True,
    ),
]


_READ_PATHS = {
    "whoami": "/api/agent/me",
    "get_event": "/api/event",
    "list_tracks": "/api/tracks",
    "list_phases": "/api/phases",
    "list_pages": "/api/pages",
    "list_projects": "/api/projects",
    "list_participants": "/api/participants",
    "list_submissions": "/api/submissions",
    "list_my_submissions": "/api/submissions/mine",
    "get_leaderboard": "/api/agent/leaderboard",
}
_CREATE_PATHS = {
    "propose_project": "/api/projects",
    "create_submission": "/api/submissions",
    "create_agent_draft": "/api/agent/submissions",
}


async def _dispatch(name: str, args: dict[str, Any]) -> dict | list:
    if name in _READ_PATHS:
        if name == "list_participants":
            args = {"per_page": 50, **args}
        if name == "list_pages":
            args = {"visible_only": True, **args}
        return await _request("GET", _READ_PATHS[name], params=args)
    if name in _CREATE_PATHS:
        body = args.copy()
        # Legacy clients omit the key. Keep those calls working and provide
        # the generated key on a connection loss so they can retry safely.
        key = body.pop("idempotency_key", None) or uuid4().hex
        return await _request("POST", _CREATE_PATHS[name], json_body=body, request_key=key)
    if name == "get_project":
        return await _request("GET", f"/api/projects/{args['project_id']}")

    submission_id = args.get("submission_id")
    path = f"/api/submissions/{submission_id}"
    if name == "get_submission":
        return await _request("GET", path)
    if name == "get_submission_status":
        return await _request("GET", f"/api/agent/submissions/{submission_id}")
    if name == "review_submission":
        return await _request("GET", f"{path}/review")
    if name == "update_submission":
        body = {k: v for k, v in args.items() if k != "submission_id"}
        if "status" in body or not body.keys() & DRAFT_FIELDS.keys():
            raise RuntimeError(
                "Specify draft fields only. Hand-in and withdrawal are separate tools."
            )
        return await _request("PATCH", path, json_body=body)
    if name in {"finalize_submission", "withdraw_submission"}:
        if args.get("confirm") is not True:
            raise RuntimeError("Explicit authorization is required.")
        if name == "withdraw_submission":
            return await _request("POST", f"{path}/withdraw")
        return await _request(
            "PATCH",
            path,
            json_body={"status": "final", "expected_revision": args["expected_revision"]},
        )
    raise RuntimeError("Unknown HackRitual tool.")


server = Server("hackritual")


@server.list_tools()
async def list_tools() -> list[mt.Tool]:
    return TOOLS


@server.call_tool()
async def call_tool(name: str, arguments: dict[str, Any]) -> mt.CallToolResult:
    try:
        result = await _dispatch(name, arguments or {})
        text = json.dumps(result, ensure_ascii=False)
        return mt.CallToolResult(content=[mt.TextContent(type="text", text=text)])
    except RuntimeError as exc:
        detail = {"error": str(exc)}
        if isinstance(exc, UncertainOutcome):
            detail["recovery"] = exc.recovery
            if exc.request_key:
                detail["idempotency_key"] = exc.request_key
        return mt.CallToolResult(
            isError=True, content=[mt.TextContent(type="text", text=json.dumps(detail))]
        )


async def main() -> None:
    async with stdio_server() as (read_stream, write_stream):
        await server.run(read_stream, write_stream, server.create_initialization_options())


if __name__ == "__main__":
    asyncio.run(main())
