# Copyright (c) 2026 the Hercules contributors
# SPDX-License-Identifier: AGPL-3.0-only

# Optional Idempotency-Key for the web app's creates, on the MCP retry store.
# Without the header a request runs exactly as before.

from django.db import transaction
from rest_framework import status
from rest_framework.response import Response

from plane.mcp.dispatch import ToolError
from plane.mcp.idempotency import idempotent


class _NotCreated(Exception):
    def __init__(self, response):
        super().__init__()
        self.response = response


def idempotent_create(request, name, create, replay):
    key = request.headers.get("Idempotency-Key")
    if key is None:
        return create()
    if not 0 < len(key) <= 128:
        return Response(
            {"error": "Idempotency-Key must be 1 to 128 characters."}, status=status.HTTP_400_BAD_REQUEST
        )

    committed = []

    def write():
        response = create()
        if response.status_code != status.HTTP_201_CREATED:
            # Release the key so a corrected request can use it.
            raise _NotCreated(response)
        transaction.on_commit(lambda: committed.append(response))
        return response, {"id": str(response.data["id"])}

    args = {"idempotency_key": key, "path": request.path, "body": request.data}
    try:
        result = idempotent(f"web:{request.user.id}", name, args, write, lambda ref: replay(ref["id"]))
    except _NotCreated as exc:
        return exc.response
    except ToolError as exc:
        # The create is stored but its key could not be recorded: answer with what was created.
        if committed:
            return committed[0]
        headers = {"Retry-After": str(exc.body["retry_after"])} if "retry_after" in exc.body else None
        return Response(exc.body, status=exc.body["http_status"], headers=headers)
    if isinstance(result, Response):
        return result
    result.pop("replayed", None)
    return Response(result, status=status.HTTP_201_CREATED, headers={"Idempotent-Replayed": "true"})
