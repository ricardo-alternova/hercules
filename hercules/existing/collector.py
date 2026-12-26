# Copyright (c) 2026 the Hercules contributors
# SPDX-License-Identifier: AGPL-3.0-only

# Record connections without retaining request payloads.
import socket
import threading

HOSTS = (b"telemetry.plane.so", b"api.github.com")


def serve(port):
    server = socket.socket()
    server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    server.bind(("0.0.0.0", port))
    server.listen(64)
    while True:
        conn, peer = server.accept()
        conn.settimeout(2)
        try:
            data = conn.recv(2048)
        except OSError:
            data = b""
        host = next((h.decode() for h in HOSTS if h in data), "-")
        control = "yes" if data == f"hercules-si4-control {host}".encode() else "no"
        print(f"CONNECT port={port} from={peer[0]} host={host} control={control}", flush=True)
        conn.close()


for port in (80, 443, 4317, 4318):
    threading.Thread(target=serve, args=(port,), daemon=True).start()
print("collector listening on 80 443 4317 4318", flush=True)
threading.Event().wait()
