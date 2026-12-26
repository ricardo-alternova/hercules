# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

# Python import
import os

# Third party import
import requests

from rest_framework import status
from rest_framework.response import Response

# Module import
from plane.license.utils.instance_value import get_configuration_value

from ..base import BaseAPIView


class UnsplashEndpoint(BaseAPIView):
    def get(self, request):
        (UNSPLASH_ACCESS_KEY,) = get_configuration_value(
            [
                {
                    "key": "UNSPLASH_ACCESS_KEY",
                    "default": os.environ.get("UNSPLASH_ACCESS_KEY"),
                }
            ]
        )
        # Check unsplash access key
        if not UNSPLASH_ACCESS_KEY:
            return Response([], status=status.HTTP_200_OK)

        # Query parameters
        query = request.GET.get("query", False)
        page = request.GET.get("page", 1)
        per_page = request.GET.get("per_page", 20)

        # Let requests encode the caller's values so they cannot add or override parameters.
        params = {"client_id": UNSPLASH_ACCESS_KEY, "page": page, "per_page": per_page}
        if query:
            params["query"] = query
        url = "https://api.unsplash.com/search/photos/" if query else "https://api.unsplash.com/photos/"

        headers = {"Content-Type": "application/json"}

        try:
            resp = requests.get(url=url, params=params, headers=headers, allow_redirects=False, timeout=10)
            return Response(resp.json(), status=resp.status_code)
        except (requests.RequestException, ValueError):
            return Response({"error": "Could not reach Unsplash"}, status=status.HTTP_502_BAD_GATEWAY)
