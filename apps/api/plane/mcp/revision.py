# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

import hashlib
import json

from django.conf import settings
from redis.exceptions import RedisError

from plane.bgtasks.copy_s3_object import sync_with_external_service
from plane.db.models import Project
from plane.settings.redis import redis_instance
from plane.utils.content_validator import validate_html_content

from .dispatch import ToolError, call
from .tools import RESOURCES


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
    digest = hashlib.sha256(canonical(body).encode()).hexdigest()[:16]
    updated_at = row.updated_at
    seconds = int(updated_at.timestamp())
    revision = f'"{seconds * 1_000_000 + updated_at.microsecond}-{digest}"'
    return {kind: body, "revision": revision, "url": object_url(kind, args, body)}


def check_editor(page_id, current):
    try:
        subscribers = redis_instance().pubsub_numsub(f"hocuspocus:{page_id}")[0][1]
    except RedisError as exc:
        raise ToolError("dependency_unavailable", "The live editor status is unavailable.", 503, retry_after=5) from exc
    if subscribers:
        raise ToolError(
            "page_open_in_editor",
            "A person has this page open in the editor; retry later.",
            409,
            retry_after=30,
            current=current,
        )


def write_page_content(request, path, page_id, html, current=None):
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
    )


def update_object(request, tool, path, args, data):
    kind = tool.resource
    resource = RESOURCES[kind]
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
        raise ToolError(
            "stale_revision", "The resource changed since your read; re-read and retry.", 412, current=current
        )
    if kind == "page" and "description_html" in data:
        write_page_content(request, path, args[resource.id_field], data.pop("description_html"), current)
    if data:
        call(request, "PATCH", path, data=data)
    return read_object(request, kind, path, args)
