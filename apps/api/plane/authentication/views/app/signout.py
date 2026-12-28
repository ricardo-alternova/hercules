# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

# Django imports
from django.views import View
from django.contrib.auth import logout
from django.http import HttpResponseRedirect
from django.utils import timezone

# Module imports
from plane.authentication.utils.host import user_ip, base_host
from plane.db.models import User


def signed_out(request):
    # Clear this origin's storage (IndexedDB, localStorage, service workers) so nothing private stays behind (SI-6).
    response = HttpResponseRedirect(base_host(request=request, is_app=True))
    response["Clear-Site-Data"] = '"storage"'
    return response


class SignOutAuthEndpoint(View):
    def post(self, request):
        # Get user
        try:
            user = User.objects.get(pk=request.user.id)
            user.last_logout_ip = user_ip(request=request)
            user.last_logout_time = timezone.now()
            user.save()
            # Log the user out
            logout(request)
            return signed_out(request)
        except Exception:
            return signed_out(request)
