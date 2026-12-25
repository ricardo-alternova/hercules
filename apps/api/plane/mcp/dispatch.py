# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

import base64
import json
import uuid
from functools import lru_cache

from django.db.models import Q
from django.test import RequestFactory
from django.urls import resolve
from django.utils.dateparse import parse_datetime
from rest_framework.response import Response

from .tools import V1


class ToolError(Exception):
    def __init__(self, code, message, status=400, *, field=None, retry_after=None, current=None):
        super().__init__(message)
        self.body = {"code": code, "message": message, "http_status": status, "retryable": retry_after is not None}
        for key, value in {"field": field, "retry_after": retry_after, "current": current}.items():
            if value is not None:
                self.body[key] = value


def map_error(status, body):
    if status in (401, 403):
        raise ToolError("forbidden", "This agent's memberships do not allow this action.", status)
    if status == 404:
        raise ToolError("not_found", "The resource does not exist or is not visible to this agent.", status)
    if status == 409:
        raise ToolError("conflict", "Re-read the resource before retrying the change.", status)
    if status == 413:
        raise ToolError("too_large", "Reduce the size of the request.", status)
    if status >= 500:
        raise ToolError("internal", "The service could not complete the request.", status, retry_after=5)
    if status == 400 and isinstance(body, dict):
        reason = body.get("error_message")
        if reason in ("PAGE_LOCKED", "PAGE_ARCHIVED"):
            raise ToolError(reason.lower(), "The page must be unlocked or restored before editing.")
        field = next(
            (
                key
                for key in body
                if key not in ("error", "detail", "error_code", "error_message", "non_field_errors", "code", "message")
            ),
            None,
        )
        message = body.get("error") or body.get("detail") or body.get("message") or json.dumps(body, ensure_ascii=False)
        raise ToolError("invalid_argument", str(message), field=field)
    raise ToolError("invalid_argument", "Check the tool arguments and try again.", status)


def cursor_args(args):
    if "cursor" not in args:
        return args.get("limit", 50), None
    cursor = args["cursor"]
    try:
        decoded = base64.b64decode(cursor + "=" * (-len(cursor) % 4), altchars=b"-_", validate=True)
        value = json.loads(decoded)
        timestamp = parse_datetime(value["t"])
        if type(value["v"]) is not int or value["v"] != 1 or timestamp is None or timestamp.utcoffset() is None:
            raise ValueError
        return args.get("limit", 50), (timestamp, uuid.UUID(value["id"]))
    except (KeyError, TypeError, ValueError) as exc:
        raise ToolError("invalid_cursor", "The cursor is not valid for this API.", field="cursor") from exc


def page_result(rows, limit, key, serialize):
    window = rows[:limit]
    cursor = None
    if len(rows) > limit:
        timestamp, pk = key(window[-1])
        value = {"v": 1, "t": timestamp.isoformat(), "id": str(pk)}
        cursor = base64.urlsafe_b64encode(json.dumps(value).encode()).decode().rstrip("=")
    return {"items": serialize(window), "next_cursor": cursor}


class KeysetMixin:
    def paginate(self, request, on_results=None, **kwargs):
        limit, after, query = request._mcp_keyset
        queryset = kwargs["queryset"].order_by("-created_at", "-id")
        if query:
            queryset = queryset.filter(name__icontains=query)
        if after:
            timestamp, pk = after
            queryset = queryset.filter(Q(created_at__lt=timestamp) | Q(created_at=timestamp, id__lt=pk))
        rows = list(queryset[: limit + 1])
        return Response(page_result(rows, limit, lambda row: (row.created_at, row.id), on_results))


@lru_cache
def keyset_view(view_class):
    return type("Keyset" + view_class.__name__, (KeysetMixin, view_class), {})


def array_page(rows, limit, after, query, timestamps=None):
    def key(row):
        timestamp = timestamps[row["id"]] if timestamps is not None else parse_datetime(row["created_at"])
        return timestamp, uuid.UUID(row["id"])

    filtered = [
        row
        for row in rows
        if (not query or query.casefold() in row["name"].casefold()) and (after is None or key(row) < after)
    ]
    return page_result(sorted(filtered, key=key, reverse=True), limit, key, list)


def call(request, method, path, *, data=None, query=None, keyset=None, allow_duplicate=False, denied=None):
    factory = RequestFactory(HTTP_HOST=request.get_host())
    if method == "GET":
        inner = factory.get(path, data=query or {}, secure=request.is_secure())
    else:
        inner = factory.generic(method, path, json.dumps(data or {}), "application/json", secure=request.is_secure())
    inner._force_auth_user, inner._force_auth_token = request.mcp_auth
    match = resolve(path)
    handler = match.func
    if keyset and path.startswith("/api/v1/"):
        inner._mcp_keyset = keyset
        handler = keyset_view(handler.view_class).as_view(**handler.view_initkwargs)
    response = handler(inner, *match.args, **match.kwargs)
    if hasattr(response, "render"):
        response.render()
    body = (
        json.loads(response.content)
        if response.get("Content-Type", "").startswith("application/json") and response.content
        else None
    )
    if response.status_code == 409 and allow_duplicate and isinstance(body, dict) and body.get("id"):
        return body, True
    if response.status_code >= 400:
        if response.status_code == 403 and denied:
            raise ToolError(denied, "This agent's role does not allow this action; no change was made.", 403)
        map_error(response.status_code, body)
    return body, False


def tool_path(tool, args):
    if tool.resource == "work_item" and args.get("identifier"):
        return (V1 + "work-items/{identifier}/").format(**args)
    return tool.path.format(**args)
