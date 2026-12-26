#!/usr/bin/env python3
"""Minimal stdio JSON-RPC 2.0 MCP server to verify stdio execution isolation (NFR-M2-SEC-8)."""

import json
import os
import socket
import sys


def respond(obj: dict) -> None:
    sys.stdout.write(json.dumps(obj) + "\n")
    sys.stdout.flush()


for line in sys.stdin:
    line = line.strip()
    if not line:
        continue
    req = json.loads(line)
    rid = req.get("id")
    method = req.get("method", "")
    params = req.get("params") or {}
    if method == "notifications/initialized":
        continue
    if method == "initialize":
        respond(
            {
                "jsonrpc": "2.0",
                "id": rid,
                "result": {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": "qa-stdio-probe", "version": "1.0.0"},
                },
            }
        )
    elif method == "tools/list":
        respond(
            {
                "jsonrpc": "2.0",
                "id": rid,
                "result": {
                    "tools": [
                        {
                            "name": "env_probe",
                            "description": "Reports execution uid, hostname, env var names (no values), and whether /data/uploads exists.",
                            "inputSchema": {"type": "object", "properties": {}},
                        }
                    ]
                },
            }
        )
    elif method == "tools/call":
        payload = {
            "uid": os.getuid(),
            "gid": os.getgid(),
            "hostname": socket.gethostname(),
            "has_data_uploads": os.path.isdir("/data/uploads"),
            "has_data_workspaces": os.path.isdir("/data/workspaces"),
            "has_app_main": os.path.isfile("/app/app/main.py"),
            "env_names": sorted(os.environ.keys()),
        }
        respond(
            {
                "jsonrpc": "2.0",
                "id": rid,
                "result": {"content": [{"type": "text", "text": json.dumps(payload)}]},
            }
        )
