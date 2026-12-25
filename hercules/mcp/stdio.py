#!/usr/bin/env python3
# Copyright (c) 2026 the Hercules contributors
# SPDX-License-Identifier: AGPL-3.0-only
"""Forward newline-delimited JSON-RPC using HERCULES_URL and HERCULES_API_KEY."""
import json
import os
import sys
import urllib.error
import urllib.request


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def main():
    url = os.environ["HERCULES_URL"].rstrip("/") + "/api/v1/mcp/"
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
        "X-Api-Key": os.environ["HERCULES_API_KEY"],
    }
    opener = urllib.request.build_opener(NoRedirect)
    for line in sys.stdin:
        if not line.strip():
            continue
        try:
            message = json.loads(line)
        except ValueError:
            print(json.dumps({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Invalid JSON"}}), flush=True)
            continue
        request = urllib.request.Request(url, data=line.encode(), headers=headers, method="POST")
        try:
            with opener.open(request, timeout=60) as response:
                body, status = response.read(), response.status
        except urllib.error.HTTPError as response:
            with response:
                body, status = response.read(), response.code
        except (OSError, ValueError):
            body, status = b"", 0
        if isinstance(message, dict) and "id" not in message:
            continue
        try:
            reply = json.loads(body)
        except ValueError:
            reply = None
        if not isinstance(reply, dict) or reply.get("jsonrpc") != "2.0":
            reply = {
                "jsonrpc": "2.0",
                "id": message.get("id") if isinstance(message, dict) else None,
                "error": {"code": -32000, "message": f"HTTP transport failed ({status})", "data": {
                    "code": "transport", "http_status": status,
                    "retryable": status == 0 or status == 429 or status >= 500,
                }},
            }
        if isinstance(message, dict) and message.get("method") == "initialize":
            version = reply.get("result", {}).get("protocolVersion")
            if version:
                headers["MCP-Protocol-Version"] = version
        print(json.dumps(reply), flush=True)


if __name__ == "__main__":
    main()
