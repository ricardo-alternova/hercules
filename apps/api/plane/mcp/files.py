# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

import base64
import hashlib
from html.parser import HTMLParser
from uuid import UUID as parse_uuid

from botocore.exceptions import ClientError
from django.conf import settings
from django.db import transaction

from plane.app.views.asset.v2 import can_modify_asset, get_owning_project_ids
from plane.db.models import FileAsset, Issue
from plane.settings.storage import S3Storage
from plane.utils.path_validator import sanitize_filename

from .dispatch import ToolError, array_page, call, cursor_args
from .tools import APP, CURSOR, KEY, LIST, OBJECT, PROJECT, PROJECT_PATH, REPLAY, STRING, UUID, register

IMAGE_TYPES = ("image/png", "image/jpeg", "image/webp", "image/gif")
FORM_SECONDS = 900
LINK_SECONDS = 300
IMAGE_CAP = 3 * 1024 * 1024
CHUNK = 1024 * 1024
SHA256 = {
    "type": "string",
    "minLength": 64,
    "maxLength": 64,
    "pattern": "^[0-9a-f]{64}$",
    "description": "Lowercase hex sha256 of the file bytes.",
}
TARGETS = {
    "work_item_attachment": (None, "issue_id"),
    "work_item_image": ("ISSUE_DESCRIPTION", "issue_id"),
    "page_image": ("PAGE_DESCRIPTION", "page_id"),
}
ASSET = {**PROJECT, "asset_id": {**UUID, "description": "Asset UUID from file metadata or an image src."}}
FILE = {"file": OBJECT}

register(
    "create_upload",
    "",
    "POST",
    {
        **PROJECT,
        "target": {
            "enum": list(TARGETS),
            "description": "Placement of the file: attachment, work-item image or page image.",
        },
        "target_id": {**UUID, "description": "Work item id or page id the file belongs to."},
        "name": {
            "type": "string",
            "minLength": 1,
            "maxLength": 255,
            "description": "Filename including its extension.",
        },
        "content_type": {**STRING, "description": "MIME type to send in the upload form."},
        "size": {"type": "integer", "minimum": 1, "description": "Exact number of file bytes."},
        "sha256": SHA256,
        "idempotency_key": KEY,
    },
    (*PROJECT, "target", "target_id", "name", "content_type", "size", "sha256", "idempotency_key"),
    {"asset_id": STRING, "upload": {"type": ["object", "null"]}, **FILE, **REPLAY},
    description="Start an upload; POST the file to upload.url with upload.fields, then call finalize_upload.",
)
register(
    "finalize_upload",
    "",
    "POST",
    {**ASSET, "idempotency_key": KEY},
    (*ASSET, "idempotency_key"),
    {**FILE, **REPLAY},
    description="Verify the uploaded bytes (size and sha256) and finish the upload; works once.",
)
register(
    "get_file",
    "",
    "GET",
    ASSET,
    ASSET,
    {**FILE, "download_url": STRING, "expires_in": {"type": "integer"}},
    description=("File metadata and a fresh 300-second link. The link works until expiry even if access is revoked."),
)
register(
    "read_image",
    "",
    "GET",
    ASSET,
    ASSET,
    FILE,
    description="Return original PNG, JPEG, WebP or GIF up to 3 MiB as image content. Use get_file for larger files.",
)
ATTACHMENTS = {**PROJECT, "work_item_id": {**UUID, "description": "UUID of the work item whose attachments to list."}}
register(
    "list_attachments",
    "",
    "GET",
    {**ATTACHMENTS, **CURSOR},
    ATTACHMENTS,
    LIST,
    description="List finished work-item attachments, newest first, with a cursor.",
)


def storage(request):
    return S3Storage(request=request)


def metadata(asset):
    target = (
        "work_item_attachment"
        if asset.entity_type == "ISSUE_ATTACHMENT"
        else ("page_image" if asset.entity_type == "PAGE_DESCRIPTION" else "work_item_image")
    )
    return {
        "asset_id": str(asset.id),
        "name": asset.attributes.get("name"),
        "content_type": asset.attributes.get("type"),
        "size": int(asset.size),
        "sha256": asset.attributes.get("sha256"),
        "uploaded": asset.is_uploaded,
        "target": target,
        "target_id": str(asset.issue_id or asset.page_id or ""),
        "inline_html": f'<image-component src="{asset.id}"></image-component>'
        if target != "work_item_attachment"
        else None,
    }


def upload_form(request, asset):
    s = storage(request)
    key = asset.asset.name + ".upload"
    kind = asset.attributes["type"]
    size = int(asset.size)
    form = s.presign_client.generate_presigned_post(
        Bucket=s.aws_storage_bucket_name,
        Key=key,
        Fields={"Content-Type": kind, "key": key},
        Conditions=[
            {"bucket": s.aws_storage_bucket_name},
            ["content-length-range", size, size],
            {"Content-Type": kind},
            {"key": key},
        ],
        ExpiresIn=FORM_SECONDS,
    )
    return {**form, "expires_in": FORM_SECONDS}


def create_upload(request, args, token_id):
    limit = settings.FILE_SIZE_LIMIT
    if args["size"] > limit:
        raise ToolError(
            "too_large", f"The file is larger than this server's limit of {limit} bytes.", 413, field="size"
        )
    entity_type, field = TARGETS[args["target"]]
    if entity_type and args["content_type"] not in IMAGE_TYPES:
        raise ToolError("invalid_argument", "Inline images must be PNG, JPEG, WebP or GIF.", field="content_type")
    external_id = f"{token_id}:{args['idempotency_key']}"
    scope = {"workspace__slug": args["workspace"], "project_id": args["project_id"], "is_deleted": False}
    asset = FileAsset.objects.filter(**scope, external_source="hercules-mcp", external_id=external_id).first()
    replayed = asset is not None
    if asset is None:
        data = {"name": args["name"], "type": args["content_type"], "size": args["size"]}
        if entity_type is None:
            path = PROJECT_PATH.format(**args) + f"work-items/{args['target_id']}/attachments/"
            try:
                body, _ = call(
                    request, "POST", path, data={**data, "external_source": "hercules-mcp", "external_id": external_id}
                )
            except ToolError as exc:
                if (
                    exc.body["code"] == "not_found"
                    and not Issue.objects.filter(
                        pk=args["target_id"], workspace__slug=args["workspace"], project_id=args["project_id"]
                    ).exists()
                ):
                    raise ToolError(
                        "invalid_argument", "The target does not exist in this project.", field="target_id"
                    ) from exc
                raise
        else:
            path = f"/api/assets/v2/workspaces/{args['workspace']}/projects/{args['project_id']}/"
            try:
                body, _ = call(
                    request,
                    "POST",
                    path,
                    data={**data, "entity_type": entity_type, "entity_identifier": args["target_id"]},
                )
            except ToolError as exc:
                if exc.body["code"] == "invalid_argument":
                    raise ToolError(
                        "invalid_argument", "The target does not exist in this project.", field="target_id"
                    ) from exc
                raise
        asset = FileAsset.objects.get(pk=body["asset_id"], **scope)
        if getattr(asset, field) is None or getattr(asset, field) != parse_uuid(args["target_id"]):
            raise ToolError("invalid_argument", "The target does not exist in this project.", field="target_id")
        asset.attributes = {**asset.attributes, "sha256": args["sha256"]}
        asset.external_source, asset.external_id = "hercules-mcp", external_id
        asset.save(update_fields=["attributes", "external_source", "external_id"])
    if replayed:
        check_upload_replay(request, args, asset)
    result = upload_result(request, asset)
    if replayed:
        result["replayed"] = True
    return result, {"type": "asset", "id": str(asset.id)}


def stream_digest(s3, bucket, key):
    body = s3.get_object(Bucket=bucket, Key=key)["Body"]
    digest, size = hashlib.sha256(), 0
    try:
        for chunk in body.iter_chunks(CHUNK):
            digest.update(chunk)
            size += len(chunk)
    finally:
        body.close()
    return size, digest.hexdigest()


def finalize_upload(request, args):
    user = request.mcp_auth[0]
    asset = (
        FileAsset.objects.select_for_update(of=("self",))
        .filter(pk=args["asset_id"], workspace__slug=args["workspace"], project_id=args["project_id"], is_deleted=False)
        .first()
    )
    if asset is None or not asset.is_project_accessible_to(user):
        raise ToolError("not_found", "The file does not exist or is not visible to this agent.", 404)
    if not can_modify_asset(user, asset):
        raise ToolError("permission_denied", "This agent's role does not allow this action; no change was made.", 403)
    if asset.is_uploaded:
        raise ToolError("already_finalized", "This upload is already finished; use its asset_id.", 409)
    expected = asset.attributes.get("sha256")
    if not expected:
        raise ToolError("invalid_argument", "This file was not started with create_upload.", field="asset_id")
    s = storage(request)
    bucket, final, staged = s.aws_storage_bucket_name, asset.asset.name, asset.asset.name + ".upload"
    try:
        s.s3_client.copy_object(Bucket=bucket, CopySource={"Bucket": bucket, "Key": staged}, Key=final)
    except ClientError as exc:
        if exc.response.get("Error", {}).get("Code") in ("NoSuchKey", "404"):
            raise ToolError(
                "upload_missing", "No uploaded file was found; POST it to the upload form, then retry.", 409
            ) from exc
        raise
    size, digest = stream_digest(s.s3_client, bucket, final)
    if size != int(asset.size) or digest != expected:
        s.s3_client.delete_object(Bucket=bucket, Key=final)
        raise ToolError(
            "checksum_mismatch",
            f"The uploaded file has {size} bytes and a different sha256; upload the right file again.",
            409,
            field="sha256",
        )
    if asset.entity_type == "ISSUE_ATTACHMENT":
        path = PROJECT_PATH.format(**args) + f"work-items/{asset.issue_id}/attachments/{asset.id}/"
        call(request, "PATCH", path, data={"is_uploaded": True}, denied="permission_denied")
    else:
        call(
            request,
            "PATCH",
            f"/api/assets/v2/workspaces/{args['workspace']}/projects/{args['project_id']}/{asset.id}/",
            data={},
            denied="permission_denied",
        )
    transaction.on_commit(lambda: s.s3_client.delete_object(Bucket=bucket, Key=staged), robust=True)
    asset.refresh_from_db()
    return {"file": metadata(asset)}, {"type": "asset", "id": str(asset.id)}


def check_owner(request, args, asset):
    if asset.page_id:
        call(request, "GET", APP.format(**args) + f"pages/{asset.page_id}/", query={"track_visit": "false"})
    elif asset.issue_id:
        call(request, "GET", PROJECT_PATH.format(**args) + f"work-items/{asset.issue_id}/")


def authorized_asset(request, args):
    asset = FileAsset.objects.filter(
        pk=args["asset_id"],
        workspace__slug=args["workspace"],
        is_deleted=False,
        entity_type__in=("ISSUE_ATTACHMENT", "ISSUE_DESCRIPTION", "PAGE_DESCRIPTION"),
    ).first()
    project_id = parse_uuid(args["project_id"])
    if asset is None or (
        asset.project_id != project_id if asset.project_id else project_id not in get_owning_project_ids(asset)
    ):
        raise ToolError("not_found", "The file does not exist or is not visible to this agent.", 404)
    if asset.entity_type == "ISSUE_ATTACHMENT" and asset.project_id:
        call(request, "GET", PROJECT_PATH.format(**args) + f"work-items/{asset.issue_id}/attachments/{asset.id}/")
    else:
        path = f"/api/assets/v2/workspaces/{args['workspace']}/"
        if asset.project_id:
            path += f"projects/{asset.project_id}/"
        call(request, "GET", path + f"{asset.id}/")
        check_owner(request, args, asset)
    return asset


def existing_file(request, args):
    asset = authorized_asset(request, args)
    s = storage(request)
    if s.get_object_metadata(asset.asset.name) is None:
        raise ToolError("file_missing", "The stored file is missing; upload it again.", 404)
    return asset, s


def get_file(request, args):
    asset, s = existing_file(request, args)
    url = s.generate_presigned_url(
        asset.asset.name,
        expiration=LINK_SECONDS,
        disposition="inline",
        filename=asset.attributes.get("name"),
        content_type=asset.attributes.get("type"),
    )
    return {"file": metadata(asset), "download_url": url, "expires_in": LINK_SECONDS}


def read_image(request, args):
    asset, s = existing_file(request, args)
    kind = asset.attributes.get("type")
    if kind not in IMAGE_TYPES:
        raise ToolError(
            "invalid_argument", "This file is not an image; use get_file for a download link.", field="asset_id"
        )
    if asset.size > IMAGE_CAP:
        raise ToolError(
            "too_large", f"The image is larger than {IMAGE_CAP} bytes; use get_file for a download link.", 413
        )
    stream = s.s3_client.get_object(Bucket=s.aws_storage_bucket_name, Key=asset.asset.name)["Body"]
    try:
        body = stream.read(IMAGE_CAP + 1)
    finally:
        stream.close()
    if len(body) > IMAGE_CAP:
        raise ToolError(
            "too_large", f"The image is larger than {IMAGE_CAP} bytes; use get_file for a download link.", 413
        )
    expected = asset.attributes.get("sha256")
    if expected and hashlib.sha256(body).hexdigest() != expected:
        raise ToolError("file_changed", "The stored file no longer matches its checksum.", 409)
    return {
        "file": metadata(asset),
        "_image": {"type": "image", "data": base64.b64encode(body).decode(), "mimeType": kind},
    }


class InlineContent(HTMLParser):
    def __init__(self):
        super().__init__()
        self.images = set()

    def handle_starttag(self, tag, attrs):
        if tag == "issue-embed-component":
            raise ToolError(
                "invalid_argument",
                "This version cannot show work-item embeds; link the work item's url instead.",
                field="description_html",
            )
        if tag == "image-component":
            self.images.add(dict(attrs).get("src") or "")


def check_inline(args):
    html = args.get("description_html")
    if not html:
        return
    content = InlineContent()
    content.feed(html)
    content.close()
    if not content.images:
        return
    ids = {}
    for src in content.images:
        try:
            image_id = parse_uuid(src)
            ids[src] = image_id if str(image_id) == src else None
        except ValueError:
            ids[src] = None
    uploaded = set(
        FileAsset.objects.filter(
            pk__in=[pk for pk in ids.values() if pk],
            workspace__slug=args["workspace"],
            project_id=args["project_id"],
            is_uploaded=True,
            is_deleted=False,
            entity_type__in=("ISSUE_DESCRIPTION", "PAGE_DESCRIPTION"),
        ).values_list("pk", flat=True)
    )
    for src, pk in sorted(ids.items()):
        if pk not in uploaded:
            raise ToolError(
                "invalid_argument", f"Image {src} is not a finished upload in this project.", field="description_html"
            )


def list_attachments(request, args):
    limit, after = cursor_args(args)
    path = PROJECT_PATH.format(**args) + f"work-items/{args['work_item_id']}/attachments/"
    rows, _ = call(request, "GET", path)
    result = array_page(rows, limit, after, None)
    assets = FileAsset.objects.in_bulk(row["id"] for row in result["items"])
    result["items"] = [
        metadata(assets[parse_uuid(row["id"])]) for row in result["items"] if parse_uuid(row["id"]) in assets
    ]
    return result


def upload_result(request, asset):
    return {
        "asset_id": str(asset.id),
        "file": metadata(asset),
        "upload": None if asset.is_uploaded else upload_form(request, asset),
    }


def check_upload_replay(request, args, asset):
    user = request.mcp_auth[0]
    if not asset.is_project_accessible_to(user):
        raise ToolError("not_found", "The file does not exist or is not visible to this agent.", 404)
    check_owner(request, args, asset)
    if not can_modify_asset(user, asset):
        raise ToolError("permission_denied", "This agent's role does not allow this action.", 403)
    file = metadata(asset)
    if (
        file["target"] != args["target"]
        or parse_uuid(file["target_id"]) != parse_uuid(args["target_id"])
        or file["name"] != (sanitize_filename(args["name"]) or "unnamed")
        or file["content_type"] != args["content_type"]
        or file["size"] != args["size"]
        or file["sha256"] != args["sha256"]
    ):
        raise ToolError(
            "idempotency_key_reused", "Choose a new key for different arguments.", 409, field="idempotency_key"
        )


def replay(request, name, args, ref):
    if name == "finalize_upload":
        asset = authorized_asset(request, {**args, "asset_id": ref["id"]})
        return {"file": metadata(asset)}
    asset = FileAsset.objects.filter(pk=ref["id"], is_deleted=False).first()
    if asset is None:
        raise ToolError("not_found", "The file does not exist or is not visible to this agent.", 404)
    check_upload_replay(request, args, asset)
    return upload_result(request, asset)


READ_TOOLS = {"get_file": get_file, "read_image": read_image, "list_attachments": list_attachments}
