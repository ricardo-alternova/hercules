# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

import base64
from copy import copy
from datetime import date, datetime, time as datetime_time
import hashlib
import json
import logging
import math
import re
import time
import uuid

import pytz
from crum import impersonate
from django.conf import settings
from django.core.exceptions import ObjectDoesNotExist
from django.http import HttpResponse, JsonResponse
from django.http.request import HttpHeaders
from django.utils.decorators import method_decorator
from django.views import View
from django.views.decorators.csrf import csrf_exempt
from jsonschema import Draft202012Validator, FormatChecker
from redis.exceptions import RedisError
from rest_framework.exceptions import AuthenticationFailed

from plane.api.middleware.api_authentication import APIKeyAuthentication
from plane.api.rate_limit import ApiKeyRateThrottle
from plane.db.models import APIToken, Issue, IssueComment, Page, Project, ProjectMember
from plane.middleware.logger import APITokenLogMiddleware

from .dispatch import ToolError, array_page, call, cursor_args, tool_path
from .idempotency import idempotent, unavailable
from .revision import object_url, read_object, update_object, write_page_content
from .tools import RESOURCES, TOOLS
from . import files

SUPPORTED = ("2025-11-25", "2025-06-18")
REQUEST_ID = re.compile(r"[A-Za-z0-9._:-]{1,64}")
LOGGER = logging.getLogger("plane.mcp")
VALIDATORS = {name: Draft202012Validator(tool.input, format_checker=FormatChecker()) for name, tool in TOOLS.items()}
FIELD_MAP = {
    "state_id": "state",
    "parent_id": "parent",
    "assignee_ids": "assignees",
    "label_ids": "labels",
    "work_item_ids": "issues",
}
DATE_ONLY = re.compile(r"^\d{4}-\d{2}-\d{2}$")
SIGNED_QUERY = re.compile(r"([?&](?:X-Amz-[A-Za-z0-9-]+|policy|signature)=)([^&#\s\"']*)", re.IGNORECASE)


def redact_value(value):
    """Return a log-only copy with signed query values, upload form secrets and image bytes masked."""
    if isinstance(value, dict):
        if value.get("type") == "image" and isinstance(value.get("data"), str):
            data = value["data"]
            raw = base64.b64decode(data + "=" * (-len(data) % 4))
            cleaned = {key: redact_value(item) for key, item in value.items() if key != "data"}
            cleaned["size"] = len(raw)
            cleaned["sha256"] = hashlib.sha256(raw).hexdigest()
            return cleaned
        result = {}
        for key, item in value.items():
            lowered = key.lower()
            if lowered in ("policy", "signature") or lowered.startswith("x-amz-"):
                result[key] = "REDACTED"
            elif key == "text" and isinstance(item, str):
                try:
                    parsed = json.loads(item)
                except ValueError:
                    result[key] = SIGNED_QUERY.sub(r"\1REDACTED", item)
                else:
                    result[key] = json.dumps(redact_value(parsed))
            elif isinstance(item, str):
                result[key] = SIGNED_QUERY.sub(r"\1REDACTED", item)
            else:
                result[key] = redact_value(item)
        return result
    if isinstance(value, list):
        return [redact_value(item) for item in value]
    if isinstance(value, str):
        return SIGNED_QUERY.sub(r"\1REDACTED", value)
    return value


def stored_description(kind, args):
    if kind == "work_item":
        queryset = Issue.objects.filter(pk=args["id"], workspace__slug=args["workspace"], project_id=args["project_id"])
    else:
        queryset = Page.objects.filter(
            pk=args["page_id"], workspace__slug=args["workspace"], projects__id=args["project_id"]
        )
    return queryset.values_list("description_html", flat=True).first() or ""


def error_data(request, code, status, *, retryable=False, **extra):
    return {
        "code": code,
        "http_status": status,
        "retryable": retryable,
        "request_id": request.mcp_id,
        **extra,
    }


def normalize_cycle_dates(args):
    if not any(
        isinstance(args.get(field), str) and DATE_ONLY.fullmatch(args[field]) for field in ("start_date", "end_date")
    ):
        return args
    project_timezone = Project.objects.values_list("timezone", flat=True).get(pk=args["project_id"])
    zone = pytz.timezone(project_timezone or "UTC")
    normalized = dict(args)
    for field in ("start_date", "end_date"):
        value = normalized.get(field)
        if isinstance(value, str) and DATE_ONLY.fullmatch(value):
            local = zone.localize(datetime.combine(date.fromisoformat(value), datetime_time.min))
            normalized[field] = local.isoformat()
    return normalized


def list_items(request, tool, path, args):
    limit, after = cursor_args(args)
    params = (limit, after, args.get("query"))
    body, _ = call(request, "GET", path, keyset=params)
    if isinstance(body, list):
        timestamps = None
        if tool.path.endswith("/members/"):
            # The owning list returns user IDs and omits membership timestamps.
            # Enrich only rows already returned by that view.
            memberships = ProjectMember.objects.filter(
                project_id=args["project_id"],
                member_id__in=[row["id"] for row in body],
                is_active=True,
            ).values_list("member_id", "created_at")
            timestamps = {str(member_id): created_at for member_id, created_at in memberships}
            body = [row for row in body if row["id"] in timestamps]
        body = array_page(body, *params, timestamps=timestamps)
    if tool.resource in RESOURCES:
        add_urls(tool.resource, args, body["items"])
    return body


def add_urls(kind, args, items):
    keys = {}
    if kind == "work_item":
        projects = {
            item.get("project") or item.get("project_id") for item in items if not item.get("project__identifier")
        }
        keys = {str(pk): name for pk, name in Project.objects.filter(pk__in=projects).values_list("id", "identifier")}
    for item in items:
        item["url"] = object_url(kind, args, item, keys)


def read_ref(request, name, tool, args, pk):
    if name == "add_comment":
        body, _ = call(request, "GET", tool_path(tool, args) + f"{pk}/")
        return {"comment": body}
    if name.startswith("add_work_items_"):
        listing = TOOLS[f"list_{tool.resource}_work_items"]
        body = list_items(request, listing, tool_path(listing, args), args)
        return {"items": body["items"]}
    resource = RESOURCES[tool.resource]
    return read_object(request, tool.resource, resource.detail.format(**{**args, resource.id_field: pk}), args)


def existing_create(kind, args, external_id):
    model = IssueComment if kind == "comment" else RESOURCES[kind].model
    queryset = model.objects.filter(
        workspace__slug=args["workspace"], external_source="hercules-mcp", external_id=external_id
    )
    if kind == "page":
        queryset = queryset.filter(projects__id=args["project_id"], project_pages__deleted_at__isnull=True)
    else:
        queryset = queryset.filter(project_id=args["project_id"])
    if kind == "comment":
        queryset = queryset.filter(issue_id=args["id"])
    return queryset.values_list("pk", flat=True).first()


def perform_write(request, name, tool, args, token_id):
    kind = tool.resource
    if kind == "cycle":
        args = normalize_cycle_dates(args)
    if kind in ("work_item", "page"):
        files.check_inline(args, "description_html", stored_description(kind, args) if tool.method == "PATCH" else "")
    elif kind == "comment":
        files.check_inline(args, "comment_html")
    path = tool_path(tool, args)
    data = {FIELD_MAP.get(field, field): args[field] for field in tool.fields if field in args}
    if tool.method == "PATCH":
        result = update_object(request, tool, path, args, data)
        return result, {"type": kind, "id": result[kind]["id"]}
    if name.startswith("add_work_items_"):
        call(request, "POST", path, data=data)
        pk = args[RESOURCES[kind].id_field]
        return read_ref(request, name, tool, args, pk), {"type": kind, "id": pk}

    external = kind == "comment" or RESOURCES[kind].external
    external_id = f"{token_id}:{args['idempotency_key']}"
    if external:
        found = existing_create(kind, args, external_id)
        if found:
            result = read_ref(request, name, tool, args, found)
            return {**result, "replayed": True}, {"type": kind, "id": str(found)}
    if external and kind != "page":
        data.update(external_source="hercules-mcp", external_id=external_id)
    html = data.pop("description_html", None) if kind == "page" else None
    body, duplicate = call(request, "POST", path, data=data, allow_duplicate=external)
    pk = body["id"]
    if kind == "page":
        RESOURCES[kind].model.objects.filter(pk=pk).update(external_source="hercules-mcp", external_id=external_id)
        if html is not None:
            write_page_content(request, path + f"{pk}/", pk, html)
    result = read_ref(request, name, tool, args, pk)
    if duplicate:
        result["replayed"] = True
    return result, {"type": kind, "id": pk}


def run_tool(request, name, args, token_id):
    tool = TOOLS[name]
    if isinstance(args, dict):
        if tool.method == "PATCH" and ("revision" not in args or args["revision"] == ""):
            raise ToolError("revision_required", "Pass the revision from your last read.", 428, field="revision")
        if tool.method != "GET" and ("idempotency_key" not in args or args["idempotency_key"] == ""):
            raise ToolError(
                "idempotency_key_required", "Pass an idempotency key for this write.", field="idempotency_key"
            )
    error = next(VALIDATORS[name].iter_errors(args), None)
    if error:
        field = next(iter(error.path), None)
        if error.validator == "required":
            field = next(key for key in error.validator_value if key not in args)
        message = (
            f"Check the value of {field} against the tool schema."
            if field
            else "Check the arguments against the tool schema."
        )
        raise ToolError("invalid_argument", message, field=field)
    if name in files.READ_TOOLS:
        return files.READ_TOOLS[name](request, args)
    if name in ("create_upload", "finalize_upload"):
        return idempotent(
            token_id,
            name,
            args,
            lambda: (
                files.create_upload(request, args, token_id)
                if name == "create_upload"
                else files.finalize_upload(request, args)
            ),
            lambda ref: files.replay(request, name, args, ref),
        )
    if tool.method != "GET":
        return idempotent(
            token_id,
            name,
            args,
            lambda: perform_write(request, name, tool, args, token_id),
            lambda ref: read_ref(request, name, tool, args, ref["id"]),
        )

    path = tool_path(tool, args)
    if tool.paginated:
        return list_items(request, tool, path, args)
    if name == "search_work_items":
        body, _ = call(
            request,
            "GET",
            path,
            query={
                "search": args["query"],
                "limit": args.get("limit", 10),
                **({"project_id": args["project_id"]} if "project_id" in args else {}),
            },
        )
        add_urls("work_item", args, body["issues"])
        return {"items": body["issues"]}
    if name == "get_me":
        body, _ = call(request, "GET", path)
        return {"user": body}
    return read_object(request, tool.resource, path, args)


def rpc_error(rpc_id, code, message, *, status=200, data=None):
    error = {"code": code, "message": message}
    if data is not None:
        error["data"] = data
    response = JsonResponse({"jsonrpc": "2.0", "id": rpc_id, "error": error}, status=status)
    response.mcp_error = True
    return response


def rpc_result(rpc_id, result):
    return JsonResponse({"jsonrpc": "2.0", "id": rpc_id, "result": result})


def invalid_constant(value):
    raise ValueError(value)


@method_decorator(csrf_exempt, name="dispatch")
class MCPView(View):
    http_method_names = ["post"]

    def dispatch(self, request, *args, **kwargs):
        supplied = request.headers.get("X-Request-Id", "")
        request.mcp_id = supplied if REQUEST_ID.fullmatch(supplied) else str(uuid.uuid4())
        response = super().dispatch(request, *args, **kwargs)
        if getattr(request, "api_key_authenticated", False):
            # The standard activity logger persists headers and response bodies.
            # Keep the correlation ID in the HTTP response and application log.
            activity_request = copy(request)
            activity_request.headers = HttpHeaders(
                {key: value for key, value in request.META.items() if key != "HTTP_X_REQUEST_ID"}
            )
            if getattr(response, "mcp_error", False):
                activity_response = HttpResponse(status=response.status_code)
            elif getattr(response, "mcp_redact_body", False):
                redacted = redact_value(json.loads(response.content))
                activity_response = HttpResponse(
                    json.dumps(redacted), status=response.status_code, content_type="application/json"
                )
            else:
                activity_response = response
            APITokenLogMiddleware(None).process_request(activity_request, activity_response, request.body)
            request.api_key_authenticated = False
        response["X-Request-Id"] = request.mcp_id
        for header in ("X-RateLimit-Remaining", "X-RateLimit-Reset"):
            if header in request.META:
                response[header] = request.META[header]
        return response

    def post(self, request):
        try:
            request.mcp_auth = APIKeyAuthentication().authenticate(request)
        except AuthenticationFailed:
            request.mcp_auth = None
        if not request.mcp_auth:
            return rpc_error(
                None,
                -32000,
                "Pass a valid X-Api-Key.",
                status=401,
                data=error_data(request, "unauthenticated", 401),
            )
        origin = request.headers.get("Origin")
        if origin is not None and origin not in settings.CORS_ALLOWED_ORIGINS:
            return rpc_error(
                None,
                -32000,
                "This Origin is not allowed.",
                status=403,
                data=error_data(request, "forbidden", 403),
            )
        protocol_error = None
        try:
            message = json.loads(request.body, parse_constant=invalid_constant)
        except (ValueError, RecursionError):
            protocol_error = rpc_error(
                None,
                -32700,
                "Pass a valid JSON-RPC message.",
                status=400,
                data=error_data(request, "invalid_request", 400),
            )
        else:
            if (
                not isinstance(message, dict)
                or message.get("jsonrpc") != "2.0"
                or not isinstance(message.get("method"), str)
                or type(message.get("id")) not in (str, int, float, type(None))
                or isinstance(message.get("id"), float)
                and not math.isfinite(message["id"])
                or not isinstance(message.get("params", {}), dict)
            ):
                protocol_error = rpc_error(
                    None,
                    -32600,
                    "Pass a JSON-RPC 2.0 request.",
                    status=400,
                    data=error_data(request, "invalid_request", 400),
                )
        if protocol_error is not None:
            message = {}
        rpc_id = message.get("id")
        method = message.get("method")
        params = message.get("params", {})
        throttle = ApiKeyRateThrottle()
        try:
            allowed = throttle.allow_request(request, self)
        except RedisError:
            error = (
                unavailable()
                if method == "tools/call"
                and isinstance(params.get("name"), str)
                and (params["name"] in TOOLS and TOOLS[params["name"]].method != "GET")
                else ToolError("dependency_unavailable", "The rate limit store is unavailable.", 503, retry_after=5)
            )
            error.body["request_id"] = request.mcp_id
            return rpc_error(rpc_id, -32000, str(error), status=503, data=error.body)
        if not allowed:
            wait = max(1, math.ceil(throttle.wait() or 60))
            error = ToolError("rate_limited", "Wait before retrying this request.", 429, retry_after=wait)
            response = rpc_error(
                rpc_id, -32000, str(error), status=429, data={**error.body, "request_id": request.mcp_id}
            )
            response["Retry-After"] = str(wait)
            return response
        if protocol_error is not None:
            return protocol_error
        if method != "initialize" and request.headers.get("MCP-Protocol-Version", SUPPORTED[0]) not in SUPPORTED:
            return rpc_error(
                rpc_id,
                -32600,
                f"Use MCP-Protocol-Version {SUPPORTED[0]} or {SUPPORTED[1]}.",
                status=400,
                data=error_data(request, "unsupported_version", 400),
            )
        if "id" not in message:
            return HttpResponse(status=202)
        if method == "initialize":
            asked = params.get("protocolVersion")
            return rpc_result(
                rpc_id,
                {
                    "protocolVersion": asked if asked in SUPPORTED else SUPPORTED[0],
                    "capabilities": {"tools": {"listChanged": False}},
                    "serverInfo": {"name": "hercules", "version": "1"},
                },
            )
        if method == "ping":
            return rpc_result(rpc_id, {})
        if method == "tools/list":
            return rpc_result(
                rpc_id,
                {
                    "tools": [
                        {
                            "name": name,
                            "description": tool.description,
                            "inputSchema": tool.input,
                            "outputSchema": tool.output,
                        }
                        for name, tool in sorted(TOOLS.items())
                    ]
                },
            )
        if method != "tools/call":
            return rpc_error(
                rpc_id,
                -32601,
                "Unknown method; use initialize, ping, tools/list or tools/call.",
                data=error_data(request, "unknown_method", 200),
            )
        name = params.get("name")
        if not isinstance(name, str) or name not in TOOLS:
            return rpc_error(
                rpc_id,
                -32602,
                "Choose a tool from tools/list.",
                data=error_data(request, "unknown_tool", 200),
            )
        return self.tool_response(request, rpc_id, name, params.get("arguments", {}))

    def tool_response(self, request, rpc_id, name, args):
        user, token = request.mcp_auth
        token_id = APIToken.objects.values_list("id", flat=True).get(token=token)
        started = time.monotonic()
        error = None
        try:
            with impersonate(user):
                result = run_tool(request, name, args, token_id)
        except ToolError as exc:
            error = exc
            if exc.body["code"] == "internal":
                LOGGER.error("Plane view failed request_id=%s", request.mcp_id)
        except ObjectDoesNotExist:
            error = ToolError("not_found", "The resource does not exist or is not visible to this agent.", 404)
        except Exception:
            LOGGER.exception("MCP call failed request_id=%s", request.mcp_id)
            error = ToolError("internal", "The service could not complete the request.", 500, retry_after=5)
        if error:
            result = {"error": {**error.body, "request_id": request.mcp_id}}
        outcome = error.body["code"] if error else "ok"
        duration_ms = int((time.monotonic() - started) * 1000)
        LOGGER.info(
            f"tool={name} outcome={outcome} duration_ms={duration_ms} request_id={request.mcp_id} token_id={token_id}"
        )
        image = result.pop("_image", None) if isinstance(result, dict) else None
        response = rpc_result(
            rpc_id,
            {
                "structuredContent": result,
                "content": [{"type": "text", "text": json.dumps(result)}] + ([image] if image else []),
                "isError": error is not None,
            },
        )
        response.mcp_error = error is not None
        response.mcp_redact_body = True
        return response
