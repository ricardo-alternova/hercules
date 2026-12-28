# Copyright (c) 2026 the Hercules contributors
# SPDX-License-Identifier: AGPL-3.0-only

from dataclasses import dataclass

from plane.db.models import Cycle, Issue, IssueView, Module, Page

STRING = {"type": "string"}
NAME = {"type": "string", "minLength": 1}
OBJECT = {"type": "object"}
UUID = {"type": "string", "format": "uuid"}
NULL_UUID = {"type": ["string", "null"], "format": "uuid"}
IDS = {"type": "array", "items": UUID}
DATE = {"type": ["string", "null"], "format": "date"}
DATE_TIME = {
    "anyOf": [DATE, {"type": "string", "format": "date-time"}],
    "description": (
        "ISO date (YYYY-MM-DD) or date-time with offset; a plain date means midnight in the project's timezone."
    ),
}
WORKSPACE = {
    "workspace": {
        "type": "string",
        "pattern": r"^[A-Za-z0-9_-]+$",
        "description": "Workspace slug from the web URL (for example atl in https://host/atl/).",
    }
}
PROJECT = {**WORKSPACE, "project_id": {**UUID, "description": "Project UUID from list_projects."}}
LIMIT = {"type": "integer", "minimum": 1, "maximum": 100}
CURSOR = {
    "cursor": {"type": "string", "maxLength": 512, "description": "next_cursor from the previous page."},
    "limit": {**LIMIT, "description": "Maximum rows to return (1-100, default 50)."},
}
KEY = {
    "type": "string",
    "pattern": r"^[A-Za-z0-9._:-]{1,128}$",
    "description": "New key per intended write; reuse it when retrying.",
}
REV = {
    "type": "string",
    "minLength": 1,
    "description": "Revision returned by the last read or write of this object.",
}
V1 = "/api/v1/workspaces/{workspace}/"
PROJECT_PATH = V1 + "projects/{project_id}/"
APP = PROJECT_PATH.replace("/api/v1/", "/api/")
ARRAY = {"type": "array", "items": OBJECT}
HTML = {
    **STRING,
    "description": "HTML; unsupported tags are stripped. Place an image with a finished file's inline_html "
    + "(an <image-component>). Embed a work item as its own block: <issue-embed-component entity_name=\"issue\" "
    + "entity_identifier=\"<work item UUID>\" project_identifier=\"<project key, e.g. CIN>\" "
    + "workspace_identifier=\"<workspace slug>\"></issue-embed-component>. The work item must be in this workspace. "
    + "Readers who can't see it get a notice.",
}
QUERY = {**STRING, "description": "Name contains, case-insensitive."}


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
    description: str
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
            "description_html": HTML,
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
            "description_html": HTML,
            "access": {"enum": [0, 1], "description": "0 public to project members, 1 private to you."},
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
            "status": {
                "type": "string",
                "enum": ["backlog", "planned", "in-progress", "paused", "completed", "cancelled"],
            },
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
            "rich_filters": {
                **OBJECT,
                "description": "The filter expression the web UI reads and applies.",
            },
            "display_filters": {**OBJECT, "description": "Layout, grouping and ordering the web UI applies."},
            "display_properties": {**OBJECT, "description": "Fields the web UI shows for each work item."},
        },
        external=False,
    ),
}

TOOLS = {}


def register(
    name, path, method, inputs, required, outputs, *, description, resource="", paginated=False, fields=(), **extra
):
    TOOLS[name] = Tool(
        path,
        method,
        description,
        schema(inputs, required, **extra),
        schema(outputs, [field for field in outputs if field != "replayed"]),
        resource,
        paginated,
        tuple(fields),
    )


LIST = {"items": ARRAY, "next_cursor": {"type": ["string", "null"]}}
REPLAY = {"replayed": {"type": "boolean"}}
register(
    "get_me",
    "/api/v1/users/me/",
    "GET",
    {},
    (),
    {"user": OBJECT},
    description="The authenticated agent's account.",
)
register(
    "list_workspaces",
    "/api/users/me/workspaces/",
    "GET",
    {**CURSOR},
    (),
    LIST,
    paginated=True,
    description="Workspaces this agent belongs to; pass a slug as workspace.",
)
register(
    "list_projects",
    V1 + "projects/",
    "GET",
    {**WORKSPACE, **CURSOR},
    WORKSPACE,
    LIST,
    paginated=True,
    description="Projects this agent is a member of, newest first, paginated.",
)
for context, description in (
    ("states", "Project states; use their IDs as state_id."),
    ("labels", "Project labels; use their IDs in label_ids."),
    ("members", "Project members; use their IDs in assignee_ids and module lead."),
):
    register(
        f"list_{context}",
        PROJECT_PATH + context + "/",
        "GET",
        {**PROJECT, **CURSOR},
        PROJECT,
        LIST,
        paginated=True,
        description=description,
    )

register(
    "search_work_items",
    V1 + "work-items/search/",
    "GET",
    {
        **PROJECT,
        "query": {**NAME, "description": "Matches work item name, sequence number or project identifier."},
        "limit": {**LIMIT, "maximum": 50},
    },
    ("workspace", "query"),
    {"items": ARRAY},
    description="Search work items by name, sequence number or project identifier.",
)

TOOL_TEXT = {
    "work_item": {
        "list": "Project work items, newest first, paginated.",
        "get": "Read one work item by project_id and id, or by identifier; returns revision and url.",
        "create": "Create a work item; returns revision and url. The same idempotency_key replays it.",
        "update": "Update a work item with the last read's revision; returns the new revision.",
    },
    "page": {
        "list": "Project pages, newest first, paginated; query filters by name.",
        "get": "Read one page with its HTML content; returns revision and url.",
        "create": "Create a page, optionally with HTML content; returns revision and url.",
        "update": "Update a page's name, access or HTML with the last read's revision; returns the new revision.",
    },
    "module": {
        "list": "Project modules, newest first, paginated; query filters by name.",
        "get": "Read one module; returns revision and url.",
        "create": "Create a module; returns revision and url.",
        "update": "Update a module with the last read's revision; returns the new revision.",
    },
    "cycle": {
        "list": "Project cycles, newest first, paginated; query filters by name.",
        "get": "Read one cycle; returns revision and url.",
        "create": "Create a cycle; returns revision and url.",
        "update": "Update a cycle with the last read's revision; returns the new revision.",
    },
    "view": {
        "list": "Project saved views, newest first, paginated; query filters by name.",
        "get": "Read one saved view; returns revision and url.",
        "create": "Create a saved view; returns revision and url.",
        "update": "Update a saved view with the last read's revision; returns the new revision.",
    },
}

for kind, resource in RESOURCES.items():
    detail = {**PROJECT, resource.id_field: UUID}
    output = {kind: OBJECT, "revision": REV, "url": STRING}
    get_required = detail
    get_extra = {}
    if kind == "work_item":
        detail = {
            **detail,
            "identifier": {
                "type": "string",
                "pattern": r"^[A-Za-z0-9_-]+-[0-9]+$",
                "description": "Work item identifier such as CIN-12; replaces project_id and id.",
            },
        }
        get_required = ("workspace",)
        get_extra = {
            "oneOf": [
                {"required": ["project_id", "id"], "not": {"required": ["identifier"]}},
                {"required": ["identifier"], "not": {"required": ["id"]}},
            ]
        }
    list_inputs = {**PROJECT, **CURSOR}
    if kind != "work_item":
        list_inputs["query"] = QUERY
    register(
        f"list_{kind}s",
        resource.path,
        "GET",
        list_inputs,
        PROJECT,
        LIST,
        description=TOOL_TEXT[kind]["list"],
        resource=kind,
        paginated=True,
    )
    register(
        f"get_{kind}",
        resource.detail,
        "GET",
        detail,
        get_required,
        output,
        description=TOOL_TEXT[kind]["get"],
        resource=kind,
        **get_extra,
    )
    register(
        f"create_{kind}",
        resource.path,
        "POST",
        {**PROJECT, **resource.fields, "idempotency_key": KEY},
        (*PROJECT, "name", "idempotency_key"),
        {**output, **REPLAY},
        description=TOOL_TEXT[kind]["create"],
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
        description=TOOL_TEXT[kind]["update"],
        resource=kind,
        fields=resource.fields,
        anyOf=[{"required": [field]} for field in resource.fields],
    )

COMMENTS = PROJECT_PATH + "work-items/{id}/comments/"
ITEM = {**PROJECT, "id": UUID}
register(
    "list_comments",
    COMMENTS,
    "GET",
    {**ITEM, **CURSOR},
    ITEM,
    LIST,
    paginated=True,
    description="Comments on a work item, newest first, paginated.",
)
register(
    "add_comment",
    COMMENTS,
    "POST",
    {
        **ITEM,
        "comment_html": {
            **NAME,
            "description": "Comment HTML; must not be empty. Same image rules as description_html; "
            + "work-item embeds are refused, link the work item's url instead.",
        },
        "idempotency_key": KEY,
    },
    (*ITEM, "comment_html", "idempotency_key"),
    {"comment": OBJECT, **REPLAY},
    description="Add an HTML comment to a work item; no revision needed.",
    resource="comment",
    fields=("comment_html",),
)

for kind in ("module", "cycle"):
    resource = RESOURCES[kind]
    inputs = {**PROJECT, resource.id_field: UUID}
    path = resource.detail + kind + "-issues/"
    register(
        f"list_{kind}_work_items",
        path,
        "GET",
        {**inputs, **CURSOR},
        inputs,
        LIST,
        description=f"Work items linked to a {kind}, newest first, paginated.",
        resource="work_item",
        paginated=True,
    )
    register(
        f"add_work_items_to_{kind}",
        path,
        "POST",
        {**inputs, "idempotency_key": KEY, "work_item_ids": {**IDS, "minItems": 1}},
        (*inputs, "idempotency_key", "work_item_ids"),
        {"items": ARRAY, **REPLAY},
        description=f"Link work items to a {kind}; an existing link is kept.",
        resource=kind,
        fields=("work_item_ids",),
    )
