# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

from dataclasses import dataclass

from plane.db.models import Cycle, Issue, IssueView, Module, Page

STRING = {"type": "string"}
NAME = {"type": "string", "minLength": 1}
OBJECT = {"type": "object"}
UUID = {"type": "string", "format": "uuid"}
NULL_UUID = {"type": ["string", "null"], "format": "uuid"}
IDS = {"type": "array", "items": UUID}
DATE = {"type": ["string", "null"], "format": "date"}
DATE_TIME = {"anyOf": [DATE, {"type": "string", "format": "date-time"}]}
WORKSPACE = {"workspace": {"type": "string", "pattern": r"^[A-Za-z0-9_-]+$"}}
PROJECT = {**WORKSPACE, "project_id": UUID}
LIMIT = {"type": "integer", "minimum": 1, "maximum": 100}
CURSOR = {"cursor": {"type": "string", "maxLength": 512}, "limit": LIMIT}
KEY = {"type": "string", "pattern": r"^[A-Za-z0-9._:-]{1,128}$"}
REV = {"type": "string", "minLength": 1}
V1 = "/api/v1/workspaces/{workspace}/"
PROJECT_PATH = V1 + "projects/{project_id}/"
APP = PROJECT_PATH.replace("/api/v1/", "/api/")
ARRAY = {"type": "array", "items": OBJECT}


def schema(properties, required, **extra):
    return {
        "type": "object",
        "properties": properties,
        "required": list(required),
        "additionalProperties": False,
        **extra,
    }


@dataclass(frozen=True)
class Tool:
    path: str
    method: str
    input: dict
    output: dict
    resource: str = ""
    paginated: bool = False
    fields: tuple = ()


@dataclass(frozen=True)
class Resource:
    path: str
    id_field: str
    model: type
    fields: dict
    external: bool = True

    @property
    def detail(self):
        return self.path + "{" + self.id_field + "}/"


RESOURCES = {
    "work_item": Resource(
        PROJECT_PATH + "work-items/",
        "id",
        Issue,
        {
            "name": NAME,
            "description_html": STRING,
            "state_id": NULL_UUID,
            "priority": {"enum": ["urgent", "high", "medium", "low", "none"]},
            "assignee_ids": IDS,
            "label_ids": IDS,
            "parent_id": NULL_UUID,
            "start_date": DATE,
            "target_date": DATE,
        },
    ),
    "page": Resource(
        APP + "pages/",
        "page_id",
        Page,
        {
            "name": NAME,
            "description_html": STRING,
            "access": {"enum": [0, 1]},
        },
    ),
    "module": Resource(
        PROJECT_PATH + "modules/",
        "module_id",
        Module,
        {
            "name": NAME,
            "description": STRING,
            "start_date": DATE,
            "target_date": DATE,
            "status": STRING,
            "lead": NULL_UUID,
            "members": IDS,
        },
    ),
    "cycle": Resource(
        PROJECT_PATH + "cycles/",
        "cycle_id",
        Cycle,
        {
            "name": NAME,
            "description": STRING,
            "start_date": DATE_TIME,
            "end_date": DATE_TIME,
        },
    ),
    "view": Resource(
        APP + "views/",
        "view_id",
        IssueView,
        {
            "name": NAME,
            "description": STRING,
            "filters": OBJECT,
            "display_filters": OBJECT,
            "display_properties": OBJECT,
        },
        external=False,
    ),
}

TOOLS = {}


def register(name, path, method, inputs, required, outputs, *, resource="", paginated=False, fields=(), **extra):
    TOOLS[name] = Tool(
        path,
        method,
        schema(inputs, required, **extra),
        schema(outputs, [field for field in outputs if field != "replayed"]),
        resource,
        paginated,
        tuple(fields),
    )


LIST = {"items": ARRAY, "next_cursor": {"type": ["string", "null"]}}
REPLAY = {"replayed": {"type": "boolean"}}
register("get_me", "/api/v1/users/me/", "GET", {}, (), {"user": OBJECT})
register("list_projects", V1 + "projects/", "GET", {**WORKSPACE, **CURSOR}, WORKSPACE, LIST, paginated=True)
for context in ("states", "labels", "members"):
    register(
        f"list_{context}", PROJECT_PATH + context + "/", "GET", {**PROJECT, **CURSOR}, PROJECT, LIST, paginated=True
    )

register(
    "search_work_items",
    V1 + "work-items/search/",
    "GET",
    {**PROJECT, "query": NAME, "limit": {**LIMIT, "maximum": 50}},
    ("workspace", "query"),
    {"items": ARRAY},
)

for kind, resource in RESOURCES.items():
    detail = {**PROJECT, resource.id_field: UUID}
    output = {kind: OBJECT, "revision": REV, "url": STRING}
    get_required = detail
    get_extra = {}
    if kind == "work_item":
        detail = {**detail, "identifier": {"type": "string", "pattern": r"^[A-Za-z0-9_-]+-[0-9]+$"}}
        get_required = ("workspace",)
        get_extra = {
            "oneOf": [
                {"required": ["project_id", "id"], "not": {"required": ["identifier"]}},
                {"required": ["identifier"], "not": {"required": ["id"]}},
            ]
        }
    list_inputs = {**PROJECT, **CURSOR}
    if kind != "work_item":
        list_inputs["query"] = STRING
    register(f"list_{kind}s", resource.path, "GET", list_inputs, PROJECT, LIST, resource=kind, paginated=True)
    register(f"get_{kind}", resource.detail, "GET", detail, get_required, output, resource=kind, **get_extra)
    register(
        f"create_{kind}",
        resource.path,
        "POST",
        {**PROJECT, **resource.fields, "idempotency_key": KEY},
        (*PROJECT, "name", "idempotency_key"),
        {**output, **REPLAY},
        resource=kind,
        fields=resource.fields,
    )
    update_inputs = {**PROJECT, resource.id_field: UUID, "revision": REV, "idempotency_key": KEY}
    register(
        f"update_{kind}",
        resource.detail,
        "PATCH",
        {**update_inputs, **resource.fields},
        update_inputs,
        {**output, **REPLAY},
        resource=kind,
        fields=resource.fields,
        anyOf=[{"required": [field]} for field in resource.fields],
    )

COMMENTS = PROJECT_PATH + "work-items/{id}/comments/"
ITEM = {**PROJECT, "id": UUID}
register("list_comments", COMMENTS, "GET", {**ITEM, **CURSOR}, ITEM, LIST, paginated=True)
register(
    "add_comment",
    COMMENTS,
    "POST",
    {**ITEM, "comment_html": NAME, "idempotency_key": KEY},
    (*ITEM, "comment_html", "idempotency_key"),
    {"comment": OBJECT, **REPLAY},
    resource="comment",
    fields=("comment_html",),
)

for kind in ("module", "cycle"):
    resource = RESOURCES[kind]
    inputs = {**PROJECT, resource.id_field: UUID}
    path = resource.detail + kind + "-issues/"
    register(
        f"list_{kind}_work_items", path, "GET", {**inputs, **CURSOR}, inputs, LIST, resource="work_item", paginated=True
    )
    register(
        f"add_work_items_to_{kind}",
        path,
        "POST",
        {**inputs, "idempotency_key": KEY, "work_item_ids": {**IDS, "minItems": 1}},
        (*inputs, "idempotency_key", "work_item_ids"),
        {"items": ARRAY, **REPLAY},
        resource=kind,
        fields=("work_item_ids",),
    )
