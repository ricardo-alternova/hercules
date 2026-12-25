# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

import base64
import hashlib
from io import BytesIO
from unittest.mock import patch
from uuid import uuid4

import pytest
from botocore.exceptions import ClientError

from plane.db.models import FileAsset, Issue
from plane.mcp.idempotency import redis_instance
from plane.tests.factories import ProjectFactory

pytestmark = pytest.mark.django_db
PAYLOAD = b"synthetic fixture image"


@pytest.fixture
def storage():
    with patch("plane.mcp.files.S3Storage") as mock:
        storage = mock.return_value
        storage.aws_storage_bucket_name = "uploads"
        storage.presign_client.generate_presigned_post.return_value = {"url": "http://localhost/", "fields": {}}
        storage.generate_presigned_url.return_value = "http://localhost/file"
        storage.s3_client.get_object.side_effect = lambda **kwargs: {"Body": ObjectBody(PAYLOAD)}
        yield storage


class ObjectBody(BytesIO):
    def iter_chunks(self, size):
        return iter(lambda: self.read(size), b"")


@pytest.fixture
def upload_args(project_scope, item):
    return {
        **project_scope,
        "target": "work_item_attachment",
        "target_id": item["work_item"]["id"],
        "name": "fixture.png",
        "content_type": "image/png",
        "size": len(PAYLOAD),
        "sha256": hashlib.sha256(PAYLOAD).hexdigest(),
        "idempotency_key": "upload",
    }


def test_form_replay_and_scope(tool, upload_args, storage, settings, api_token):
    args = upload_args
    assert (
        tool("create_upload", ("invalid_argument", 400), **{**args, "sha256": args["sha256"] + "\n"})["field"]
        == "sha256"
    )
    assert (
        tool("create_upload", ("too_large", 413), **{**args, "size": settings.FILE_SIZE_LIMIT + 1})["field"] == "size"
    )
    assert not FileAsset.objects.exists()
    assert (
        tool(
            "create_upload",
            ("invalid_argument", 400),
            **{
                **args,
                "target": "work_item_image",
                "content_type": "application/pdf",
            },
        )["field"]
        == "content_type"
    )
    other_project = ProjectFactory()
    other_issue = Issue.objects.create(name="Other", project=other_project, workspace=other_project.workspace)
    assert (
        tool(
            "create_upload",
            ("invalid_argument", 400),
            **{
                **args,
                "target": "work_item_image",
                "target_id": str(other_issue.id),
            },
        )["field"]
        == "target_id"
    )
    result = tool("create_upload", **args)
    pk = result["asset_id"]
    form = storage.presign_client.generate_presigned_post.call_args.kwargs
    key = FileAsset.objects.get(pk=pk).asset.name + ".upload"
    assert form == {
        "Bucket": "uploads",
        "Key": key,
        "Fields": {"Content-Type": "image/png", "key": key},
        "Conditions": [
            {"bucket": "uploads"},
            ["content-length-range", len(PAYLOAD), len(PAYLOAD)],
            {"Content-Type": "image/png"},
            {"key": key},
        ],
        "ExpiresIn": 900,
    }
    assert tool("create_upload", **args)["replayed"]
    assert tool("create_upload", ("idempotency_key_reused", 409), **{**args, "name": "changed.png"})
    cache = redis_instance()
    cache.delete("hercules:mcp:idem:" + hashlib.sha256(f"{api_token.id}|create_upload|upload".encode()).hexdigest())
    assert tool("create_upload", **args)["asset_id"] == pk
    assert FileAsset.objects.filter(issue_id=args["target_id"]).count() == 1


def test_interrupted_finalize_and_replay(
    tool, project_scope, upload_args, storage, django_capture_on_commit_callbacks, mock_celery
):
    result = tool("create_upload", **upload_args)
    pk = result["asset_id"]
    args = {**project_scope, "asset_id": pk, "idempotency_key": "finish"}
    client = storage.s3_client
    client.copy_object.side_effect = ClientError({"Error": {"Code": "NoSuchKey"}}, "CopyObject")
    tool("finalize_upload", ("upload_missing", 409), **args)
    assert FileAsset.objects.filter(pk=pk, is_uploaded=False).exists()
    client.copy_object.side_effect = None
    for wrong in (b"", bytes(len(PAYLOAD))):
        client.get_object.side_effect = None
        client.get_object.return_value = {"Body": ObjectBody(wrong)}
        tool("finalize_upload", ("checksum_mismatch", 409), **args)
        assert FileAsset.objects.filter(pk=pk, is_uploaded=False).exists()
    client.get_object.return_value = {"Body": ObjectBody(PAYLOAD)}
    client.delete_object.reset_mock()
    mock_celery.reset_mock()
    with django_capture_on_commit_callbacks(execute=True):
        finished = tool("finalize_upload", **args)
        client.delete_object.assert_not_called()
    assert finished["file"]["uploaded"]
    assert client.delete_object.call_args.kwargs["Key"].endswith(".upload")
    assert tool("finalize_upload", **args) == {**finished, "replayed": True}
    tool("finalize_upload", ("already_finalized", 409), **{**args, "idempotency_key": "again"})
    assert sum(call.kwargs.get("type") == "attachment.activity.created" for call in mock_celery.call_args_list) == 1


def test_reads_and_attachment_list(rpc, tool, project_scope, upload_args, storage):
    result = tool("create_upload", **upload_args)
    args = {**project_scope, "asset_id": result["asset_id"]}
    tool("finalize_upload", **args, idempotency_key="finish")
    assert tool("get_file", **args)["expires_in"] == 300
    assert storage.generate_presigned_url.call_args.kwargs["expiration"] == 300
    result = rpc("tools/call", {"name": "read_image", "arguments": args}).json()["result"]
    assert not result["isError"]
    assert set(result["structuredContent"]) == {"file"}
    assert base64.b64decode(result["content"][1]["data"]) == PAYLOAD
    assert result["content"][1]["mimeType"] == "image/png"
    assert tool("list_attachments", **project_scope, work_item_id=upload_args["target_id"])["items"] == [
        result["structuredContent"]["file"]
    ]
    row = FileAsset.objects.get(pk=args["asset_id"])
    original = row.attributes["sha256"]
    row.attributes["sha256"] = "0" * 64
    row.save(update_fields=["attributes"])
    tool("read_image", ("file_changed", 409), **args)
    row.attributes["sha256"] = original
    row.size = 4 * 1024 * 1024
    row.save(update_fields=["size", "attributes"])
    tool("read_image", ("too_large", 413), **args)
    row.attributes["type"] = "application/pdf"
    row.save(update_fields=["attributes"])
    tool("read_image", ("invalid_argument", 400), **args)
    storage.get_object_metadata.return_value = None
    for name in ("get_file", "read_image"):
        tool(name, ("file_missing", 404), **args)


@pytest.mark.parametrize("resource", ["page", "work_item"])
@pytest.mark.parametrize(
    "html",
    [
        "<ISSUE-EMBED-COMPONENT></ISSUE-EMBED-COMPONENT>",
        "<image-component src='unknown'></image-component>",
    ],
)
def test_inline_refusals(tool, project_scope, resource, html):
    error = tool(
        f"create_{resource}",
        ("invalid_argument", 400),
        **project_scope,
        name="Synthetic inline refusal",
        description_html=html,
        idempotency_key=str(uuid4()),
    )
    assert error["field"] == "description_html"


@pytest.mark.django_db(transaction=True)
def test_concurrent_finalize_has_one_winner(tool, project_scope, upload_args, storage, api_token):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    from django.db import connections
    from rest_framework.test import APIClient

    upload = tool("create_upload", **upload_args)
    ready = Barrier(2)

    def finalize(key):
        try:
            client = APIClient()
            ready.wait(timeout=5)
            response = client.post(
                "/api/v1/mcp/",
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "tools/call",
                    "params": {
                        "name": "finalize_upload",
                        "arguments": {
                            **project_scope,
                            "asset_id": upload["asset_id"],
                            "idempotency_key": key,
                        },
                    },
                },
                format="json",
                HTTP_X_API_KEY=api_token.token,
            ).json()["result"]
            return response["structuredContent"]["error"]["code"] if response["isError"] else "ok"
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(finalize, ("first", "second"))) == ["already_finalized", "ok"]
    assert FileAsset.objects.filter(pk=upload["asset_id"], is_uploaded=True).exists()
    assert storage.s3_client.copy_object.call_count == 1


def test_inline_image_requires_a_finished_upload(tool, project_scope, upload_args, storage):
    upload = tool("create_upload", **{**upload_args, "target": "work_item_image"})
    error = tool(
        "create_work_item",
        ("invalid_argument", 400),
        **project_scope,
        name="Synthetic image refusal",
        description_html=upload["file"]["inline_html"],
        idempotency_key="unfinished-inline",
    )
    assert error["field"] == "description_html"
