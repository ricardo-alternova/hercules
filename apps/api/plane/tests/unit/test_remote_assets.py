# Copyright (c) 2026 the Hercules contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

import json
import re
from pathlib import Path

import pytest
from django.template.loader import render_to_string

API_ROOT = Path(__file__).resolve().parents[3]
TEMPLATES = API_ROOT / "templates"
SEED_DATA = API_ROOT / "plane" / "seeds" / "data"
RESOURCE = re.compile(r"""\b(?:src|href)\s*=\s*["']?(https?://[^\s"'<>]+)""", re.I)
REMOTE_CSS = re.compile(r"""url\(\s*["']?https?://|@import\b""", re.I)
VENDOR_HOST = re.compile(
    r"plane\.so|plane\.sh|github\.com/makeplane|planepowers|mailinblue\.com|imagekit\.io|"
    r"plane-marketing\.s3|fonts\.(googleapis|gstatic)\.com|bootstrapcdn\.com|code\.jquery\.com|cdn\.jsdelivr\.net",
    re.I,
)
REMOTE_SEED_IMAGE = re.compile(r"""<image-component\b[^>]*\bsrc\s*=\s*["'](?:https?:)?//""", re.I)
pytestmark = pytest.mark.unit


def test_templates_have_no_literal_remote_resources():
    for path in sorted(TEMPLATES.rglob("*.html")):
        source = path.read_text(encoding="utf-8")
        assert not RESOURCE.search(source), path
        assert not REMOTE_CSS.search(source), path


def test_mail_templates_render_with_only_context_urls():
    url = "http://127.0.0.1:8000/synthetic"
    context = dict.fromkeys(
        (
            "abs_url",
            "current_site",
            "forgot_password_url",
            "invitation_url",
            "issue_url",
            "login_url",
            "mirror",
            "profile_url",
            "project_url",
            "unsubscribe",
            "user_preference",
            "webhook_url",
        ),
        url,
    )
    actor = {"first_name": "Synthetic", "last_name": "User", "avatar_url": url}
    context.update(
        first_name="Synthetic",
        code="123456",
        issue={"name": "Synthetic item", "issue_identifier": "SYN-1"},
        receiver={"email": "receiver@example.com"},
        data=[
            {
                "actor_detail": actor,
                "changes": {
                    "state": {"old_value": ["Backlog"], "new_value": ["Done"]},
                    "link": {"old_value": [], "new_value": [url]},
                },
            }
        ],
        comments=[{"actor_detail": actor}],
    )
    mail = sorted((TEMPLATES / "emails").rglob("*.html"))
    assert len(mail) == 11
    for path in mail:
        name = path.relative_to(TEMPLATES).as_posix()
        rendered = render_to_string(name, context)
        assert set(RESOURCE.findall(rendered)) <= {url}, name
        assert not REMOTE_CSS.search(rendered), name


def test_seed_has_no_vendor_hosts_or_remote_image_components():
    for path in sorted(SEED_DATA.glob("*.json")):
        source = path.read_text(encoding="utf-8")
        assert not VENDOR_HOST.search(source), path
        for record in json.loads(source):
            assert not REMOTE_SEED_IMAGE.search(record.get("description_html") or ""), path
