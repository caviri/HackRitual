#!/usr/bin/env python3
"""Dependency-free HackRitual client shipped inside the Claude Code plugin."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import uuid
from http.cookiejar import CookieJar
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPCookieProcessor, HTTPRedirectHandler, Request, build_opener
from zipfile import BadZipFile, ZipFile


class ClientError(Exception):
    pass


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        # Neither a login body nor a key may follow a redirect.
        return None


def origin() -> str:
    url = os.getenv("HACKRITUAL_API_URL", "")
    try:
        parsed = urlsplit(url)
        valid = (
            parsed.hostname
            and parsed.username is None
            and parsed.password is None
            and parsed.path in ("", "/")
            and not parsed.query
            and not parsed.fragment
            and not re.search(r"[\s\\?#]", url)
            and parsed.port != 0
            and (
                parsed.scheme == "https"
                or (
                    parsed.scheme == "http" and parsed.hostname in {"localhost", "127.0.0.1", "::1"}
                )
            )
        )
    except ValueError:
        valid = False
    if not valid:
        raise ClientError("Set HACKRITUAL_API_URL to an HTTPS origin or HTTP loopback origin.")
    return url.rstrip("/")


def segment(value: str) -> str:
    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", value):
        raise ClientError("Expected an ID from the event.")
    return value


def select(row, *keys):
    return {k: row[k] for k in keys if k in row}


class Client:
    def __init__(self):
        self.base = origin()
        self.http = build_opener(NoRedirect)
        self.headers = {"Accept": "application/json"}

    def agent(self):
        key = os.getenv("HACKRITUAL_API_KEY", "")
        if not re.fullmatch(r"ak_[a-zA-Z0-9_-]+", key):
            raise ClientError("Provide HACKRITUAL_API_KEY in the environment.")
        self.headers["X-API-Key"] = key

    def keeper(self):
        password = os.getenv("HACKRITUAL_KEEPER_PASSWORD")
        if not password:
            raise ClientError("Provide HACKRITUAL_KEEPER_PASSWORD in the environment.")
        self.http = build_opener(NoRedirect, HTTPCookieProcessor(CookieJar()))
        user = self.call("/auth/login", "POST", {"password": password})["user"]
        if user["role"] != "admin":
            raise ClientError("This account is not a keeper.")

    def open(self, path, method="GET", body=None, headers=None):
        request = Request(
            self.base + "/api" + path,
            data=body,
            method=method,
            headers={**self.headers, **(headers or {})},
        )
        try:
            return self.http.open(request, timeout=30)
        except HTTPError as exc:
            with exc:
                reason = {
                    401: "Check the credential for this role.",
                    403: "The account cannot perform this action.",
                    404: "No such record is available to this account.",
                    409: "Refresh the event and review the latest version before continuing.",
                    422: "Check the request fields and their types.",
                    429: "Rate or submission limit reached. Stop and check the event.",
                    507: "Storage is full. Contact a keeper.",
                }.get(exc.code, "Check the event before retrying.")
                raise ClientError(f"HTTP {exc.code}. {reason}") from None

    def call(self, path, method="GET", data=None, key=None):
        headers = {}
        body = None
        if data is not None:
            body = json.dumps(data, allow_nan=False).encode()
            headers["Content-Type"] = "application/json"
        if key:
            headers["Idempotency-Key"] = segment(key)
        with self.open(path, method, body, headers) as response:
            if response.headers.get_content_type() != "application/json":
                raise ClientError("The event did not return a JSON receipt.")
            return json.load(response)


def fields(path: Path, allowed: set[str]) -> dict:
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict) or not data:
        raise ClientError("Provide a non-empty JSON object.")
    if unknown := set(data) - allowed:
        raise ClientError(f"Unexpected input fields: {', '.join(sorted(unknown))}")
    if "payload" in data:
        payload = data.pop("payload")
        if not isinstance(payload, dict):
            raise ClientError("payload must be a JSON object.")
        data["payload_json"] = json.dumps(payload, sort_keys=True, allow_nan=False)
    return data


TYPES = {
    ".txt": "text/plain",
    ".md": "text/markdown",
    ".csv": "text/csv",
    ".pdf": "application/pdf",
    ".json": "application/json",
    ".zip": "application/zip",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
}


def attach(client: Client, path: str, file: Path):
    mime = TYPES.get(file.suffix.lower())
    if not mime or not file.is_file() or re.search(r'["\x00-\x1f]', file.name):
        raise ClientError("Choose an evidence file with a supported name and type.")
    limit = 10 * 1024 * 1024
    with file.open("rb") as source:
        raw = source.read(limit + 1)
    if not 0 < len(raw) <= limit:
        raise ClientError("Evidence must be non-empty and at most 10 MiB.")
    digest = hashlib.sha256(raw).hexdigest()
    for item in client.call(path):
        if not item["is_public"] and item["sha256"] == digest:
            return item
    boundary = uuid.uuid4().hex
    body = (
        (
            f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{file.name}"\r\n'
            f"Content-Type: {mime}\r\n\r\n"
        ).encode()
        + raw
        + f"\r\n--{boundary}--\r\n".encode()
    )
    headers = {"Content-Type": f"multipart/form-data; boundary={boundary}"}
    with client.open(path, "POST", body, headers) as response:
        receipt = json.load(response)
    if receipt["sha256"] != digest or receipt["is_public"]:
        raise ClientError("Evidence receipt did not match. Review the entry before retrying.")
    return receipt


def participant(client: Client, args):
    client.agent()
    command = args.command
    if command == "whoami":
        return select(
            client.call("/agent/me"), "id", "name", "status", "participant_id", "participants"
        )
    if command == "mine":
        return [
            select(row, "id", "participant_id", "project_id", "title", "status", "version")
            for row in client.call("/submissions/mine")
        ]
    if command == "propose":
        proposal = fields(args.input, {"title", "description", "track_id"})
        proposal["proposed_by_participant_id"] = segment(args.participant)
        record = client.call("/projects", "POST", proposal, args.request_id)
        if not record.get("id") or record["proposed_by_participant_id"] != args.participant:
            raise ClientError("Proposal receipt did not match. Check projects before retrying.")
        return record

    allowed = {"title", "description", "result", "payload"}
    if command == "draft":
        data = fields(args.input, allowed)
        data.update(participant_id=segment(args.participant), project_id=segment(args.project))
        record = client.call("/submissions", "POST", data, args.request_id)
        if (
            not record.get("id")
            or record["participant_id"] != args.participant
            or record["project_id"] != args.project
            or record["version"] < 1
        ):
            raise ClientError("Draft receipt did not match. Check mine before retrying.")
    else:
        path = "/submissions/" + segment(args.id)
        if command == "status":
            return client.call("/agent" + path)
        if command == "attach":
            return attach(client, path + "/files", args.file)
        if command == "review":
            review = client.call(path + "/review")
            sub = review["submission"]
            sub["has_private_payload"] = bool(sub.pop("payload_json", None))
            return review
        patch = fields(args.input, allowed) if command == "edit" else {"status": "final"}
        patch["expected_revision"] = args.revision
        record = client.call(path, "PATCH", patch)
        if record["id"] != args.id or (command == "finalize" and record["status"] != "final"):
            raise ClientError("Update receipt did not match. Check status before retrying.")
    return select(record, "id", "participant_id", "project_id", "version", "status", "title")


def checked_event(client: Client, args):
    event = client.call("/event")
    if args.confirm_event != event["id"]:
        raise ClientError("Use --confirm-event with the exact event ID after checking the target.")
    return event


def manage(client: Client, args):
    if args.command == "keeper":
        client.keeper()
        dashboard = client.call("/admin/dashboard")
        return select(dashboard, "event", "metrics")
    event = checked_event(client, args)
    client.keeper()
    if args.command == "registration":
        return client.call(
            "/admin/event/config", "PATCH", {"registration_open": args.setting == "open"}
        )
    if args.command == "extend":
        body = {"action": args.action, "until": args.until, "reason": args.reason}
        return client.call("/admin/event/extend", "POST", body)
    if event["state"] != args.previous:
        raise ClientError("The current event state does not match --from. Read event again.")
    body = {
        "state": args.state,
        "reason": args.reason,
        "confirm": args.previous == "FROZEN" and args.state == "OPEN",
    }
    result = client.call("/admin/event/state", "POST", body)
    return select(result, "id", "previous_state", "state", "transitioned_at")


def download(client: Client, path, args, *, size=None):
    # Do not follow names from Content-Disposition, overwrite an existing file,
    # or leave a partial private archive on a failed request.
    mime = {"zip": "application/zip", "html": "text/html", "json": "application/json"}
    digest = hashlib.sha256()
    with client.open(path, headers={"Accept": mime[args.format]}) as response:
        if response.headers.get_content_type() != mime[args.format]:
            raise ClientError("Unexpected download type. Check the event.")
        expected = size if size is not None else int(response.headers.get("Content-Length", 0))
        fd = os.open(
            args.out, os.O_RDWR | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600
        )
        try:
            with os.fdopen(fd, "w+b") as target:
                while chunk := response.read(65536):
                    digest.update(chunk)
                    target.write(chunk)
                length = target.tell()
                if not length or (expected and length != expected):
                    raise ClientError("Incomplete download.")
                target.seek(0)
                if args.format == "zip":
                    with ZipFile(target) as archive:
                        manifest = json.loads(archive.read("manifest.json"))
                        if (
                            archive.testzip()
                            or manifest["privacy"]["redaction_mode"] != args.mode
                            or ("audit_log.json" in archive.namelist()) != args.audit
                            or (args.private and manifest["event"]["id"] != args.confirm_event)
                        ):
                            raise ClientError(
                                "Archive did not match the requested privacy settings."
                            )
                elif (
                    args.format == "json"
                    and json.load(target)["schema"] != "hackritual.showcase.v1"
                ):
                    raise ClientError("Unknown showcase format.")
        except BaseException:
            args.out.unlink(missing_ok=True)
            raise
    return {
        "path": str(args.out),
        "size_bytes": length,
        "sha256": digest.hexdigest(),
        "visibility": args.mode,
    }


def export(client: Client, args):
    args.mode = "private" if args.private else "public"
    options = {"redaction_mode": args.mode, "include_audit": args.audit}
    if args.command == "preview":
        client.keeper()
        return client.call("/admin/export/preview?" + urlencode(options))
    if args.out.exists() or args.out.is_symlink():
        raise ClientError("Output path already exists. Choose a fresh destination.")
    if args.format != "zip":
        if args.private or args.audit or args.confirm_event:
            raise ClientError("Private or audit settings require a ZIP.")
        return download(client, f"/export/showcase.{args.format}?dl=1", args)
    if args.private:
        checked_event(client, args)
    client.keeper()
    receipt = client.call("/admin/export", "POST", options)
    if receipt["status"] != "ready" or receipt["redaction_mode"] != args.mode:
        raise ClientError("Archive was not confirmed. Check the keeper console.")
    path = "/admin/export/" + segment(receipt["export_id"]) + "/download"
    return download(client, path, args, size=receipt["size_bytes"])


PUBLIC = ("event", "projects", "tracks", "pages", "leaderboard")
STATES = ("DRAFT", "OPEN", "FROZEN", "FINAL", "ARCHIVED")


def arguments():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    sub = parser.add_subparsers(dest="command", required=True)
    for name in (*PUBLIC, "request-id", "whoami", "mine", "keeper"):
        sub.add_parser(name)
    for name in ("propose", "draft"):
        command = sub.add_parser(name)
        command.add_argument("--participant", required=True)
        if name == "draft":
            command.add_argument("--project", required=True)
        command.add_argument("--input", type=Path, required=True)
        command.add_argument("--request-id", type=segment, required=True)
    for name in ("status", "review", "edit", "attach", "finalize"):
        command = sub.add_parser(name)
        command.add_argument("id", help="Submission ID")
        if name in ("edit", "finalize"):
            command.add_argument("--revision", required=True, help="Digest returned by review")
        if name == "edit":
            command.add_argument("--input", type=Path, required=True)
        if name == "attach":
            command.add_argument("--file", type=Path, required=True)
    for name in ("registration", "transition", "extend"):
        command = sub.add_parser(name)
        command.add_argument("--confirm-event", required=True, help="Current event ID")
        if name == "registration":
            command.add_argument("setting", choices=("open", "closed"))
            continue
        command.add_argument("--reason", required=True)
        if name == "transition":
            command.add_argument("state", choices=STATES[1:])
            command.add_argument("--from", dest="previous", choices=STATES[:-1], required=True)
        else:
            command.add_argument("action", choices=("register", "teams", "propose", "submit"))
            command.add_argument("--until", required=True, help="ISO timestamp with UTC offset")
    for name in ("preview", "export"):
        command = sub.add_parser(name)
        command.add_argument("--private", action="store_true")
        command.add_argument("--audit", action="store_true")
        if name == "export":
            command.add_argument("format", choices=("html", "json", "zip"))
            command.add_argument("--out", type=Path, required=True)
            command.add_argument("--confirm-event", help="Required for private ZIPs")
    return parser.parse_args()


def run(args):
    if args.command == "request-id":
        return {"request_id": str(uuid.uuid4())}
    client = Client()
    if args.command in PUBLIC:
        return client.call("/" + args.command)
    if args.command in ("keeper", "transition", "registration", "extend"):
        return manage(client, args)
    if args.command in ("export", "preview"):
        return export(client, args)
    return participant(client, args)


if __name__ == "__main__":
    try:
        print(json.dumps(run(arguments()), indent=2))
    except ClientError as exc:
        sys.exit(str(exc))
    except (OSError, URLError, BadZipFile, ValueError, TypeError, KeyError):
        sys.exit(
            "Could not confirm the operation. Check input, destination and event before retrying."
        )
