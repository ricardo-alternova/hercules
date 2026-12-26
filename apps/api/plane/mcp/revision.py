# Copyright (c) 2026 the Hercules contributors
# SPDX-License-Identifier: AGPL-3.0-only

import hashlib
import json
import os

import requests
from django.conf import settings
from redis.exceptions import RedisError

from plane.db.models import Project
from plane.settings.redis import redis_instance
from plane.utils.content_validator import validate_html_content
from plane.utils.exception_logger import log_exception
from plane.utils.url import normalize_url_path

from .dispatch import ToolError, call
from .tools import RESOURCES

REVISION_FIELDS = {
    "work_item": (
        "name",
        "description_html",
        "state",
        "priority",
        "assignees",
        "labels",
        "parent",
        "start_date",
        "target_date",
    ),
    "page": ("name", "description_html", "description_binary_sha256", "access"),
    "module": ("name", "description", "start_date", "target_date", "status", "lead", "members"),
    "cycle": ("name", "description", "start_date", "end_date"),
    "view": ("name", "description", "rich_filters", "display_filters", "display_properties"),
}


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def object_url(kind, args, body, project_keys=None):
    base = settings.WEB_URL.rstrip("/")
    workspace = args["workspace"]
    project_id = body.get("project_id") or body.get("project") or args.get("project_id")
    if kind == "work_item":
        identifier = body.get("project__identifier") or (project_keys or {}).get(str(project_id))
        if identifier is None:
            identifier = Project.objects.values_list("identifier", flat=True).get(pk=project_id)
        return f"{base}/{workspace}/browse/{identifier}-{body['sequence_id']}/"
    return f"{base}/{workspace}/projects/{project_id}/{kind}s/{body['id']}/"


def revision_value(kind, body):
    payload = {}
    for field in REVISION_FIELDS[kind]:
        value = body.get(field)
        if isinstance(value, list):
            value = sorted(value)
        payload[field] = value
    digest = hashlib.sha256(canonical(payload).encode()).hexdigest()[:16]
    return f'"{digest}"'


def read_object(request, kind, path, args):
    resource = RESOURCES[kind]
    body, _ = call(request, "GET", path, query={"track_visit": "false"} if kind == "page" else None)
    if not body or not body.get("id"):
        raise ToolError("not_found", "The resource does not exist or is not visible to this agent.", 404)
    row = resource.model.objects.get(pk=body["id"])
    if kind == "page":
        body["description_binary_sha256"] = hashlib.sha256(row.description_binary or b"").hexdigest()
        for field in ("issue_ids", "label_ids", "project_ids"):
            if isinstance(body.get(field), list):
                body[field].sort()
    return {kind: body, "revision": revision_value(kind, body), "url": object_url(kind, args, body)}


def check_editor(page_id, current):
    try:
        subscribers = redis_instance().pubsub_numsub(f"hocuspocus:{page_id}")[0][1]
    except RedisError as exc:
        raise ToolError("dependency_unavailable", "The live editor status is unavailable.", 503, retry_after=5) from exc
    if subscribers:
        raise ToolError(
            "page_open_in_editor",
            "A person has this page open in the editor; ask them to close it, then retry.",
            409,
            retry_after=30,
            current=current,
        )


def live_document_url():
    base = os.environ.get("HERCULES_LIVE_URL")
    if not base:
        return None
    return normalize_url_path(f"{base.rstrip('/')}/live/convert-document/")


def sync_with_external_service(entity_name, description_html):
    url = live_document_url()
    if not url:
        raise ToolError(
            "dependency_unavailable",
            "Page content writes are not configured on this server; ask the operator to set HERCULES_LIVE_URL.",
            503,
        )
    try:
        response = requests.post(
            url,
            json={
                "description_html": description_html,
                "variant": "document" if entity_name == "PAGE" else "rich",
            },
            headers={"live-server-secret-key": settings.LIVE_SERVER_SECRET_KEY},
            timeout=30,
        )
        if response.status_code == 200:
            return response.json()
    except requests.RequestException as exc:
        log_exception(exc)
    return {}


def prepare_page_content(page_id, html, current=None):
    check_editor(page_id, current)
    valid, message, sanitized = validate_html_content(html)
    if not valid:
        raise ToolError("invalid_argument", message, field="description_html")
    html = sanitized if sanitized is not None else html
    converted = sync_with_external_service("PAGE", html)
    if (
        not isinstance(converted, dict)
        or not converted.get("description_binary")
        or "description_json" not in converted
    ):
        raise ToolError(
            "dependency_unavailable", "The live editor service did not convert the page.", 503, retry_after=5
        )
    return html, converted


def apply_page_content(request, path, page_id, html, converted, current=None):
    check_editor(page_id, current)
    call(
        request,
        "PATCH",
        path + "description/",
        data={
            "description_html": html,
            "description_binary": converted["description_binary"],
            "description_json": converted["description_json"],
        },
        denied="permission_denied",
    )


def write_page_content(request, path, page_id, html, current=None):
    html, converted = prepare_page_content(page_id, html, current)
    apply_page_content(request, path, page_id, html, converted, current)


def stale_revision(current):
    raise ToolError(
        "stale_revision",
        "The resource changed since your read; retry with current.revision.",
        412,
        current=current,
    )


def update_object(request, tool, path, args, data):
    kind = tool.resource
    resource = RESOURCES[kind]
    row = None
    if kind == "page" and "description_html" in data:
        # Convert before locking the row so the live editor and web saves are never blocked by the converter.
        current = read_object(request, kind, path, args)
        if args["revision"] != current["revision"]:
            stale_revision(current)
        row = prepare_page_content(args[resource.id_field], data.pop("description_html"), current)
    rows = resource.model.objects.filter(pk=args[resource.id_field], workspace__slug=args["workspace"])
    rows = (
        rows.filter(projects__id=args["project_id"]) if kind == "page" else rows.filter(project_id=args["project_id"])
    )
    if not rows.select_for_update(of=("self",)).first():
        # Let the owner of the route decide whether missing resources are hidden or forbidden.
        read_object(request, kind, path, args)
        raise ToolError("not_found", "The resource does not exist.", 404)
    current = read_object(request, kind, path, args)
    if args["revision"] != current["revision"]:
        stale_revision(current)
    if row is not None:
        html, converted = row
        apply_page_content(request, path, args[resource.id_field], html, converted, current)
    if data:
        call(request, "PATCH", path, data=data, denied="permission_denied")
    return read_object(request, kind, path, args)
