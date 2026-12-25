# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

import hashlib
from io import BytesIO
from unittest.mock import patch
from uuid import uuid4

import pytest
from rest_framework.test import APIClient

from plane.db.models import APIToken, FileAsset, Page, Project, WorkspaceMember
from plane.tests.factories import ProjectMemberFactory, UserFactory

pytestmark = pytest.mark.django_db
BYTES = b"synthetic file"


def succeeded(response):
    return response.status_code < 400


def rpc(client, tool_name, **arguments):
    response = client.post(
        "/api/v1/mcp/",
        {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": tool_name, "arguments": arguments}},
        format="json",
    ).json()
    assert "result" in response, response
    return not response["result"]["isError"]


@pytest.mark.parametrize("role", ["admin", "member", "guest", "nonmember", "deactivated"])
@pytest.mark.parametrize("target", ["attachment", "work_item_image", "page_image", "private_page"])
@patch("plane.mcp.files.S3Storage")
def test_file_permissions(mock_storage, role, target, project_scope, item, page, workspace, mock_celery):
    project_id = project_scope["project_id"]
    slug = workspace.slug
    user = UserFactory(email=f"{role}@hercules.test")
    WorkspaceMember.objects.create(workspace=workspace, member=user, role=15)
    if role != "nonmember":
        ProjectMemberFactory(
            project_id=project_id,
            member=user,
            role={"admin": 20, "guest": 5}.get(role, 15),
            is_active=role != "deactivated",
        )
    Project.objects.filter(pk=project_id).update(guest_view_all_features=False)
    api_key = APIToken.objects.create(user=user, label="Synthetic file guard", token=f"mcp-file-{uuid4()}")
    agent = APIClient()
    agent.credentials(HTTP_X_API_KEY=api_key.token)
    session = APIClient()
    session.force_authenticate(user=user)
    v1 = f"/api/v1/workspaces/{slug}/projects/{project_id}/"
    app = f"/api/workspaces/{slug}/projects/{project_id}/"
    assets = f"/api/assets/v2/workspaces/{slug}/projects/{project_id}/"
    issue_id, page_id = item["work_item"]["id"], page["page"]["id"]
    if target == "private_page":
        Page.objects.filter(pk=page_id).update(access=1)
    is_page = target in ("page_image", "private_page")
    entity_type = (
        "PAGE_DESCRIPTION" if is_page else ("ISSUE_ATTACHMENT" if target == "attachment" else "ISSUE_DESCRIPTION")
    )
    target_id = page_id if is_page else issue_id
    asset_type = "page_image" if is_page else ("work_item_attachment" if target == "attachment" else target)
    attributes = {"name": "fixture.png", "type": "image/png", "sha256": hashlib.sha256(BYTES).hexdigest()}
    asset = FileAsset(
        project_id=project_id,
        workspace=workspace,
        entity_type=entity_type,
        created_by=user,
        **({"page_id": page_id} if is_page else {"issue_id": issue_id}),
        attributes=attributes,
        size=len(BYTES),
        asset="fixture/source.png",
        is_uploaded=True,
    )
    asset.save(disable_auto_set_user=True)
    storage = mock_storage.return_value
    storage.generate_presigned_url.return_value = "http://localhost/fixture"
    storage.presign_client.generate_presigned_post.return_value = {"url": "http://localhost/", "fields": {}}

    class Body(BytesIO):
        def iter_chunks(self, size):
            return iter(lambda: self.read(size), b"")

    storage.s3_client.get_object.side_effect = lambda **kwargs: {"Body": Body(BYTES)}
    if target == "attachment":
        path = f"{v1}work-items/{issue_id}/attachments/"
        asset_visible = succeeded(agent.get(f"{path}{asset.id}/"))
        read_expected = asset_visible
        create_expected = succeeded(
            agent.post(path, {"name": attributes["name"], "type": "image/png", "size": len(BYTES)}, format="json")
        )
    else:
        asset_visible = succeeded(session.get(f"{assets}{asset.id}/"))
        read_expected = asset_visible
        if is_page:
            page_visible = succeeded(session.get(f"{app}pages/{page_id}/?track_visit=false"))
            if target == "private_page":
                read_expected = read_expected and page_visible
            elif read_expected:
                assert page_visible
        create_expected = succeeded(
            session.post(
                assets,
                {
                    "name": attributes["name"],
                    "type": "image/png",
                    "size": len(BYTES),
                    "entity_type": entity_type,
                    "entity_identifier": target_id,
                },
                format="json",
            )
        )
    for name in ("get_file", "read_image"):
        assert rpc(agent, name, **project_scope, asset_id=str(asset.id)) == read_expected, (role, target, name)
    assert (
        rpc(
            agent,
            "create_upload",
            **project_scope,
            target=asset_type,
            target_id=target_id,
            name=attributes["name"],
            content_type="image/png",
            size=len(BYTES),
            sha256=attributes["sha256"],
            idempotency_key="create",
        )
        == create_expected
    ), (role, target)
    FileAsset.objects.filter(pk=asset.id).update(is_uploaded=False)
    confirm = f"{path}{asset.id}/" if target == "attachment" else f"{assets}{asset.id}/"
    confirmer = agent if target == "attachment" else session
    # The finish path requires access to the owning asset as well as permission
    # to confirm it. The bare app PATCH checks only the latter.
    confirm_allowed = succeeded(confirmer.patch(confirm, {}, format="json"))
    expected = asset_visible and confirm_allowed
    FileAsset.objects.filter(pk=asset.id).update(is_uploaded=False)
    assert rpc(agent, "finalize_upload", **project_scope, asset_id=str(asset.id), idempotency_key="finish") == expected

    if target == "page_image" and role == "member":
        FileAsset.objects.filter(pk=asset.id).update(project_id=None, is_uploaded=True)
        assert rpc(agent, "get_file", **project_scope, asset_id=str(asset.id))
        assert not rpc(agent, "get_file", **{**project_scope, "project_id": str(uuid4())}, asset_id=str(asset.id))


"""SI-2 matrix: attachments, public and private page images, work-item images ×
admin, member, restricted guest, non-member and deactivated member. Compare
read/create/finalize outcomes with the owning REST and session paths. Private
pages require readable page content as well as asset access. Real storage
expiry is verified by hercules/agent/mcp_flow.py.
"""
