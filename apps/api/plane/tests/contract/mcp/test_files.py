# Copyright (c) 2026 the Hercules contributors
# SPDX-License-Identifier: AGPL-3.0-only

import base64
import hashlib
from io import BytesIO
from unittest.mock import patch
from uuid import uuid4

import pytest
from botocore.exceptions import ClientError
from django.conf import settings

from plane.db.models import APIToken, FileAsset, Issue, Page, ProjectPage, WorkspaceMember
from plane.mcp import files as mcp_files
from plane.mcp.idempotency import redis_instance
from plane.tests.factories import ProjectFactory, ProjectMemberFactory, UserFactory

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
    error = tool("create_upload", ("too_large", 413), **{**args, "size": mcp_files.UPLOAD_MAX + 1})
    assert error["field"] == "size" and str(mcp_files.UPLOAD_MAX) in error["message"]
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
    error = tool(
        "create_upload",
        ("not_found", 404),
        **{
            **args,
            "target": "work_item_image",
            "target_id": str(other_issue.id),
        },
    )
    assert error["field"] == "target_id"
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
def test_inline_refusals(tool, project_scope, resource):
    html = "<image-component src='unknown'></image-component>"
    error = tool(
        f"create_{resource}",
        ("invalid_argument", 400),
        **project_scope,
        name="Synthetic inline refusal",
        description_html=html,
        idempotency_key=str(uuid4()),
    )
    assert error["field"] == "description_html"


def embed(item_id, slug):
    return (
        f'<issue-embed-component entity_name="issue" entity_identifier="{item_id}" '
        f'project_identifier="MCP" workspace_identifier="{slug}"></issue-embed-component>'
    )


@pytest.mark.parametrize("resource", ["page", "work_item"])
@pytest.mark.parametrize("kind", ["valid", "path", "foreign-slug"])
def test_new_embed_refused(tool, project_scope, item, page, resource, kind):
    # Plane v1.5.3 stays the restore fallback and its editors drop embeds, so agents only link work items
    item_id = "../../../../../users/me" if kind == "path" else item["work_item"]["id"]
    slug = "another-workspace" if kind == "foreign-slug" else project_scope["workspace"]
    html = embed(item_id, slug)
    error = tool(
        f"create_{resource}",
        ("invalid_argument", 400),
        **project_scope,
        name="Embed refused",
        description_html=html,
        idempotency_key=f"embed-create-{resource}",
    )
    assert error["field"] == "description_html" and error["message"] == mcp_files.EMBED_REFUSED
    id_field = "page_id" if resource == "page" else "id"
    scope = {**project_scope, id_field: (page if resource == "page" else item)[resource]["id"]}
    current = tool(f"get_{resource}", **scope)
    error = tool(
        f"update_{resource}",
        ("invalid_argument", 400),
        **scope,
        description_html=f"<p>text</p>{html}",
        revision=current["revision"],
        idempotency_key=f"embed-update-{resource}",
    )
    assert error["field"] == "description_html" and error["message"] == mcp_files.EMBED_REFUSED
    assert "issue-embed-component" not in tool(f"get_{resource}", **scope)[resource]["description_html"]


@pytest.mark.parametrize("resource", ["page", "work_item"])
def test_stored_embed_survives_update(tool, project_scope, item, page, resource, monkeypatch):
    # stored embeds (v1 API or earlier content) to a deleted or foreign item stay through an agent edit
    stored = embed(uuid4(), project_scope["workspace"]) + embed(item["work_item"]["id"], "another-workspace")
    model, pk = (Page, page["page"]["id"]) if resource == "page" else (Issue, item["work_item"]["id"])
    model.objects.filter(pk=pk).update(description_html=f"<p>before</p>{stored}")
    monkeypatch.setattr(
        "plane.mcp.revision.sync_with_external_service",
        lambda _kind, _html: {
            "description_binary": base64.b64encode(b"synthetic-document").decode(),
            "description_json": {"type": "doc", "content": []},
        },
    )
    scope = {**project_scope, ("page_id" if resource == "page" else "id"): pk}
    current = tool(f"get_{resource}", **scope)
    updated = tool(
        f"update_{resource}",
        **scope,
        description_html=current[resource]["description_html"].replace("before", "after"),
        revision=current["revision"],
        idempotency_key="stored-embed-kept",
    )
    assert "<p>after</p>" in updated[resource]["description_html"]
    assert stored in tool(f"get_{resource}", **scope)[resource]["description_html"]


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


def test_upload_headroom_at_issuance_and_replay(tool, project_scope, upload_args, storage, api_token):
    from plane.mcp.revision import canonical

    args = {**upload_args, "size": mcp_files.UPLOAD_MAX, "idempotency_key": "max"}
    result = tool("create_upload", **args)
    form = storage.presign_client.generate_presigned_post.call_args.kwargs
    assert ["content-length-range", mcp_files.UPLOAD_MAX, mcp_files.UPLOAD_MAX] in form["Conditions"]
    row = FileAsset.objects.get(pk=result["asset_id"])
    row.size = settings.FILE_SIZE_LIMIT
    row.save(update_fields=["size"])
    replayed_args = {**args, "size": settings.FILE_SIZE_LIMIT}
    payload = hashlib.sha256(
        canonical({key: value for key, value in replayed_args.items() if key != "idempotency_key"}).encode()
    ).hexdigest()
    cache_key = "hercules:mcp:idem:" + hashlib.sha256(f"{api_token.id}|create_upload|max".encode()).hexdigest()
    redis_instance().set(
        cache_key,
        canonical({"state": "done", "payload": payload, "ref": {"type": "asset", "id": result["asset_id"]}}),
        ex=60,
    )
    error = tool("create_upload", ("too_large", 413), **replayed_args)
    assert error["field"] == "size" and str(mcp_files.UPLOAD_MAX) in error["message"]


def test_comment_inline_rules(tool, project_scope, upload_args, storage, workspace, create_user, item):
    unfinished = tool(
        "create_upload", **{**upload_args, "target": "work_item_image", "idempotency_key": "comment-src"}
    )["asset_id"]
    scope = {**project_scope, "id": item["work_item"]["id"]}
    error = tool(
        "add_comment",
        ("invalid_argument", 400),
        **scope,
        comment_html=f'<p>x</p><image-component src="{unfinished}"></image-component>',
        idempotency_key="comment-foreign",
    )
    assert error["field"] == "comment_html"
    error = tool(
        "add_comment",
        ("invalid_argument", 400),
        **scope,
        comment_html="<p>x</p><issue-embed-component></issue-embed-component>",
        idempotency_key="comment-embed",
    )
    assert error["field"] == "comment_html"
    assert error["message"] == "Comments cannot show work-item embeds; link the work item's url instead."
    error = tool(
        "add_comment",
        ("invalid_argument", 400),
        **scope,
        comment_html=(
            f'<p>x</p><image-component src="{unfinished}" src="https://example.invalid/x.png"></image-component>'
        ),
        idempotency_key="comment-duplicate",
    )
    assert error["field"] == "comment_html" and "repeats an attribute" in error["message"]
    asset = FileAsset(
        project_id=scope["project_id"],
        workspace=workspace,
        entity_type="COMMENT_DESCRIPTION",
        issue_id=scope["id"],
        created_by=create_user,
        attributes={"name": "comment.png", "type": "image/png"},
        size=1,
        asset="comment/source.png",
        is_uploaded=True,
    )
    asset.save(disable_auto_set_user=True)
    result = tool(
        "add_comment",
        **scope,
        comment_html=f'<p>x</p><image-component src="{asset.id}"></image-component>',
        idempotency_key="comment-existing-asset",
    )
    assert asset.id.__str__() in result["comment"]["comment_html"]


@pytest.mark.parametrize("resource", ["page", "work_item"])
@pytest.mark.parametrize(
    "html",
    [
        '<image-component src="https://a.invalid/x.png" src="https://b.invalid/y.png"></image-component>',
        '<issue-embed-component entity_name="issue" entity_name="page"></issue-embed-component>',
    ],
)
def test_duplicate_inline_attributes_refused(tool, project_scope, resource, html):
    error = tool(
        f"create_{resource}",
        ("invalid_argument", 400),
        **project_scope,
        name="Duplicate attributes",
        description_html=html,
        idempotency_key=f"dup-{resource}",
    )
    assert error["field"] == "description_html" and "repeats an attribute" in error["message"]


@pytest.mark.parametrize("resource", ["work_item", "page"])
def test_existing_external_image_is_kept_on_update(tool, project_scope, item, page, resource, monkeypatch):
    legacy = '<p>legacy</p><image-component src="https://example.invalid/legacy.png" width="10"></image-component>'
    if resource == "work_item":
        pk = item["work_item"]["id"]
        Issue.objects.filter(pk=pk).update(description_html=legacy)
        scope = {**project_scope, "id": pk}
        current = tool("get_work_item", **scope)
        html = current["work_item"]["description_html"]
        updated = tool(
            "update_work_item",
            **scope,
            description_html=html.replace("<p>legacy</p>", "<p>legacy kept</p>"),
            revision=current["revision"],
            idempotency_key="legacy-keep",
        )
        assert 'src="https://example.invalid/legacy.png"' in updated["work_item"]["description_html"]
        assert "legacy kept" in updated["work_item"]["description_html"]
        current = tool("get_work_item", **scope)
        html = current["work_item"]["description_html"]
        for key, candidate in (
            ("new", html + '<image-component src="https://example.invalid/new.png"></image-component>'),
            ("data", '<p>new</p><image-component src="data:image/png;base64,AAAA"></image-component>'),
            ("attrs", html.replace('width="10"', 'width="20"')),
        ):
            error = tool(
                "update_work_item",
                ("invalid_argument", 400),
                **scope,
                description_html=candidate,
                revision=current["revision"],
                idempotency_key=f"refuse-{key}",
            )
            assert error["field"] == "description_html"
    else:
        pk = page["page"]["id"]
        Page.objects.filter(pk=pk).update(description_html=legacy)
        scope = {**project_scope, "page_id": pk}
        monkeypatch.setattr(
            "plane.mcp.revision.sync_with_external_service",
            lambda _kind, _html: {
                "description_binary": base64.b64encode(b"synthetic-document").decode(),
                "description_json": {"type": "doc", "content": []},
            },
        )
        current = tool("get_page", **scope)
        html = current["page"]["description_html"]
        updated = tool(
            "update_page",
            **scope,
            description_html=html.replace("<p>legacy</p>", "<p>legacy kept</p>"),
            revision=current["revision"],
            idempotency_key="legacy-keep",
        )
        assert 'src="https://example.invalid/legacy.png"' in updated["page"]["description_html"]
        assert "legacy kept" in updated["page"]["description_html"]
        current = tool("get_page", **scope)
        html = current["page"]["description_html"]
        for key, candidate in (
            ("new", html + '<image-component src="https://example.invalid/new.png"></image-component>'),
            ("data", '<p>new</p><image-component src="data:image/png;base64,AAAA"></image-component>'),
            ("attrs", html.replace('width="10"', 'width="20"')),
        ):
            error = tool(
                "update_page",
                ("invalid_argument", 400),
                **scope,
                description_html=candidate,
                revision=current["revision"],
                idempotency_key=f"refuse-{key}",
            )
            assert error["field"] == "description_html"


def test_unfinished_reads_after_authorization(tool, rpc, project_scope, upload_args, storage):
    result = tool("create_upload", **upload_args)
    args = {**project_scope, "asset_id": result["asset_id"]}
    for name in ("get_file", "read_image"):
        error = tool(name, ("upload_not_finished", 409), **args)
        assert error["message"] == "This upload is not finished; call finalize_upload first."
        assert "field" not in error
        response = rpc("tools/call", {"name": name, "arguments": args}).json()["result"]
        assert response["isError"] and response["structuredContent"]["error"]["code"] == "upload_not_finished"
    image = tool("create_upload", **{**upload_args, "target": "work_item_image", "idempotency_key": "pending-image"})
    image_args = {**project_scope, "asset_id": image["asset_id"]}
    for name in ("get_file", "read_image"):
        error = tool(name, ("upload_not_finished", 409), **image_args)
        assert "field" not in error


def test_activity_log_redacts_file_responses(rpc, tool, project_scope, upload_args, storage, monkeypatch):
    from plane.bgtasks.logger_task import log_to_postgres
    from plane.db.models import APIActivityLog

    monkeypatch.setattr("plane.middleware.logger.process_logs.delay", lambda log_data: log_to_postgres(log_data))
    storage.generate_presigned_url.return_value = (
        "http://localhost/file?X-Amz-Algorithm=AWS4-HMAC-SHA256&X-Amz-Credential=CREDSECRET%2F20261225"
        "&X-Amz-Date=20261225T000000Z&X-Amz-Expires=300&X-Amz-SignedHeaders=host&X-Amz-Signature=SIGSECRET"
    )
    storage.presign_client.generate_presigned_post.return_value = {
        "url": "http://localhost/upload",
        "fields": {
            "key": "staging.upload",
            "Content-Type": "image/png",
            "policy": "POLICYSECRET",
            "x-amz-signature": "FORMSIGSECRET",
            "x-amz-credential": "CREDSECRET",
            "x-amz-algorithm": "AWS4-HMAC-SHA256",
            "x-amz-date": "20261225T000000Z",
        },
    }
    created = tool("create_upload", **upload_args)
    args = {**project_scope, "asset_id": created["asset_id"]}
    tool("finalize_upload", **args, idempotency_key="finish")
    link = tool("get_file", **args)
    assert "SIGSECRET" in link["download_url"]
    response = rpc("tools/call", {"name": "read_image", "arguments": args}).json()["result"]
    assert base64.b64decode(response["content"][1]["data"]) == PAYLOAD
    rows = list(APIActivityLog.objects.all())
    assert rows
    bodies = "\n".join(row.response_body or "" for row in rows)
    for secret in (
        "SIGSECRET",
        "POLICYSECRET",
        "FORMSIGSECRET",
        "CREDSECRET",
        base64.b64encode(PAYLOAD).decode(),
    ):
        assert secret not in bodies
    assert "REDACTED" in bodies
    assert str(len(PAYLOAD)) in bodies
    assert hashlib.sha256(PAYLOAD).hexdigest() in bodies
    ordinary = rpc("tools/call", {"name": "get_me", "arguments": {}})
    logged = APIActivityLog.objects.filter(body__contains="get_me").order_by("-created_at").first()
    assert logged.response_body == ordinary.content.decode()


def agent_for(workspace, project_id, role, email):
    from rest_framework.test import APIClient

    user = UserFactory(email=email)
    WorkspaceMember.objects.create(workspace=workspace, member=user, role=15)
    ProjectMemberFactory(project_id=project_id, member=user, role=role)
    token = APIToken.objects.create(user=user, label="Synthetic finalize agent", token=f"mcp-final-{uuid4()}")
    client = APIClient()
    client.credentials(HTTP_X_API_KEY=token.token)
    return client


def test_finalize_refused_by_role_writes_nothing(tool, project_scope, upload_args, storage, workspace):
    pk = tool("create_upload", **upload_args)["asset_id"]
    member = agent_for(workspace, project_scope["project_id"], 15, "finalize-member@hercules.test")
    response = member.post(
        "/api/v1/mcp/",
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {
                "name": "finalize_upload",
                "arguments": {**project_scope, "asset_id": pk, "idempotency_key": "member-finish"},
            },
        },
        format="json",
    ).json()["result"]["structuredContent"]
    assert response["error"]["code"] == "permission_denied", response
    storage.s3_client.copy_object.assert_not_called()
    storage.s3_client.delete_object.assert_not_called()
    assert FileAsset.objects.filter(pk=pk, is_uploaded=False).exists()


def test_checksum_mismatch_removes_the_final_object(tool, project_scope, upload_args, storage):
    pk = tool("create_upload", **upload_args)["asset_id"]
    final = FileAsset.objects.get(pk=pk).asset.name
    storage.s3_client.get_object.side_effect = None
    storage.s3_client.get_object.return_value = {"Body": ObjectBody(b"wrong bytes")}
    error = tool("finalize_upload", ("checksum_mismatch", 409), **project_scope, asset_id=pk, idempotency_key="bad")
    assert f"expected {len(PAYLOAD)}" in error["message"]
    copied = storage.s3_client.copy_object.call_args.kwargs["Key"]
    assert copied == final
    assert storage.s3_client.delete_object.call_args.kwargs == {"Bucket": "uploads", "Key": final}


def test_asset_from_another_project_is_not_found(tool, project_scope, page, storage, workspace, create_user):
    other = ProjectFactory(workspace=workspace, identifier="OTH")
    ProjectMemberFactory(project=other, member=create_user, role=20)
    ProjectPage.objects.create(project=other, page_id=page["page"]["id"], workspace=workspace)
    issue = Issue.objects.create(name="Other project item", project=other, workspace=workspace)
    assets = []
    for entity_type, owner in (
        ("ISSUE_ATTACHMENT", {"issue_id": issue.id}),
        ("ISSUE_DESCRIPTION", {"issue_id": issue.id}),
        ("PAGE_DESCRIPTION", {"page_id": page["page"]["id"]}),
    ):
        asset = FileAsset(
            project_id=other.id,
            workspace=workspace,
            entity_type=entity_type,
            created_by=create_user,
            attributes={"name": "other.png", "type": "image/png"},
            size=len(PAYLOAD),
            asset=f"fixture/other-{entity_type}.png",
            is_uploaded=True,
            **owner,
        )
        asset.save(disable_auto_set_user=True)
        assets.append(asset)
    for asset in assets:
        assert tool("get_file", project_id=str(other.id), workspace=workspace.slug, asset_id=str(asset.id))
        for name in ("get_file", "read_image"):
            tool(name, ("not_found", 404), **project_scope, asset_id=str(asset.id))
