# Copyright (c) 2026 the Hercules contributors
# SPDX-License-Identifier: AGPL-3.0-only

# SI-4 collector: answers as every vendor host (copy.sh aliases) on every TCP port and records
# each connection without retaining request payloads. planted=yes marks compat's own test connection.
import re
import selectors
import socket
import threading

VENDOR = re.compile(rb"(?<![a-z0-9.-])(?:[a-z0-9.-]*plane\.so|api\.github\.com)", re.IGNORECASE)


def record(conn, port, peer):
    conn.settimeout(2)
    try:
        data = conn.recv(2048)
    except OSError:
        data = b""
    match = VENDOR.search(data)
    host = match.group().decode().lower() if match else "-"
    planted = "yes" if data == f"hercules-si4-planted {host}".encode() else "no"
    print(f"CONNECT port={port} from={peer} host={host} planted={planted}", flush=True)
    conn.close()


listeners = selectors.DefaultSelector()
for port in range(1, 65536):
    server = socket.socket()
    server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        server.bind(("0.0.0.0", port))
    except OSError:  # Docker's embedded DNS holds a port or two on 127.0.0.11, unreachable from other containers
        server.close()
        continue
    server.listen(64)
    server.setblocking(False)
    listeners.register(server, selectors.EVENT_READ, port)
print("collector answering as every vendor host on every TCP port; planted=no is a real reporter", flush=True)
while True:
    for key, _ in listeners.select():
        try:
            conn, peer = key.fileobj.accept()
        except BlockingIOError:
            continue
        threading.Thread(target=record, args=(conn, key.data, peer[0]), daemon=True).start()
