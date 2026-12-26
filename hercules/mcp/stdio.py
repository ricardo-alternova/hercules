#!/usr/bin/env python3
# Copyright (c) 2026 the Hercules contributors
# SPDX-License-Identifier: AGPL-3.0-only
"""Stdio MCP adapter for Hercules. Set HERCULES_URL to the Hercules base URL (for example
http://localhost) and HERCULES_API_KEY to an agent's API token. Reads one JSON-RPC message
per line and posts it to HERCULES_URL/api/v1/mcp/, printing one reply line."""
import json
import os
import sys
import urllib.error
import urllib.request


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def main():
    missing = [name for name in ("HERCULES_URL", "HERCULES_API_KEY") if not os.environ.get(name)]
    if missing:
        print(
            f"stdio.py: set {' and '.join(missing)}; HERCULES_URL is the Hercules base URL and "
            "HERCULES_API_KEY an agent API token",
            file=sys.stderr,
        )
        sys.exit(2)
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
            error = {
                "code": -32700,
                "message": "Pass a valid JSON-RPC message.",
                "data": {"code": "invalid_request", "http_status": 0, "retryable": False},
            }
            print(json.dumps({"jsonrpc": "2.0", "id": None, "error": error}), flush=True)
            continue
        request = urllib.request.Request(url, data=line.encode(), headers=headers, method="POST")
        try:
            with opener.open(request, timeout=60) as response:
                body, status, failure = response.read(), response.status, None
        except urllib.error.HTTPError as response:
            with response:
                body, status, failure = response.read(), response.code, None
        except (OSError, ValueError) as error:
            body, status, failure = b"", 0, f"Cannot reach {url}: {error}"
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
                "error": {
                    "code": -32000,
                    "message": failure or f"HTTP transport failed ({status})",
                    "data": {
                        "code": "transport",
                        "http_status": status,
                        "retryable": status == 0 or status == 429 or status >= 500,
                    },
                },
            }
        if isinstance(message, dict) and message.get("method") == "initialize":
            version = reply.get("result", {}).get("protocolVersion")
            if version:
                headers["MCP-Protocol-Version"] = version
        print(json.dumps(reply), flush=True)


if __name__ == "__main__":
    main()
