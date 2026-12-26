# Copyright (c) 2026 the Hercules contributors
# SPDX-License-Identifier: AGPL-3.0-only

from django.urls import path

from .views import MCPView

urlpatterns = [path("", MCPView.as_view())]
