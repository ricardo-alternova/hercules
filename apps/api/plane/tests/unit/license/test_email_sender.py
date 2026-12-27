# Copyright (c) 2026 the Hercules contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Unit tests for the default mail sender."""

import pytest

from plane.license.utils.instance_value import get_email_configuration


def sender(monkeypatch, settings, web_url, email_from=None):
    settings.SKIP_ENV_VAR = False
    settings.WEB_URL = web_url
    if email_from is None:
        monkeypatch.delenv("EMAIL_FROM", raising=False)
    else:
        monkeypatch.setenv("EMAIL_FROM", email_from)
    return get_email_configuration()[-1]


@pytest.mark.unit
def test_default_sender_uses_the_web_url_host(monkeypatch, settings):
    assert sender(monkeypatch, settings, "https://pm.example.test:8443/") == "Hercules <noreply@pm.example.test>"


@pytest.mark.unit
def test_empty_sender_counts_as_unset(monkeypatch, settings):
    assert sender(monkeypatch, settings, "https://pm.example.test", "") == "Hercules <noreply@pm.example.test>"


@pytest.mark.unit
@pytest.mark.parametrize("web_url", [None, ""])
def test_default_sender_without_web_url_is_localhost(monkeypatch, settings, web_url):
    assert sender(monkeypatch, settings, web_url) == "Hercules <noreply@localhost>"


@pytest.mark.unit
def test_configured_sender_comes_first(monkeypatch, settings):
    configured = "Ops <ops@example.test>"
    assert sender(monkeypatch, settings, "https://pm.example.test", configured) == configured
