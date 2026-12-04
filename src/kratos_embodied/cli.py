"""CLI and stdio MCP server for standalone Kratos package."""

from __future__ import annotations

import argparse
from dataclasses import asdict
import json
import sys

from .catalog import KRATOS_REPOS
from .runtime import KratosRuntime


def _serve_mcp(rt: KratosRuntime) -> None:
    tools = [
        {
            "name": "kratos_plan_mission",
            "description": "Plan an embodied drone/robot coalition and safe dispatch across Kratos repos.",
            "inputSchema": {"type": "object", "properties": {"mission": {"type": "string"}}, "required": ["mission"]},
        }
    ] + rt.export_mcp_tools()
    for line in sys.stdin:
        raw = line.strip()
        if not raw:
            continue
        req = json.loads(raw)
        method, req_id, params = req.get("method"), req.get("id"), req.get("params") or {}
        if method == "initialize":
            resp = {"jsonrpc": "2.0", "id": req_id, "result": {"protocolVersion": "2024-11-05", "serverInfo": {"name": "kratos-embodied", "version": "0.1.0"}, "capabilities": {"tools": {}}}}
        elif method == "notifications/initialized":
            continue
        elif method == "tools/list":
            resp = {"jsonrpc": "2.0", "id": req_id, "result": {"tools": tools}}
        elif method == "tools/call":
            name = str(params.get("name", ""))
            args = dict(params.get("arguments") or {})
            out = rt.plan_mission(str(args["mission"])) if name == "kratos_plan_mission" else rt.invoke(name, action=str(args.get("action", "inspect")), params=dict(args.get("params") or {}), dry_run=bool(args.get("dry_run", True)))
            resp = {"jsonrpc": "2.0", "id": req_id, "result": {"content": [{"type": "text", "text": json.dumps(out, indent=2)}]}}
        else:
            resp = {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32601, "message": f"Method not found: {method}"}}
        sys.stdout.write(json.dumps(resp) + "\n")
        sys.stdout.flush()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="kratos", description="Standalone Kratos embodied robotics & sim CLI")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("catalog")
    sub.add_parser("tools")
    sub.add_parser("mcp")
    inv = sub.add_parser("invoke")
    inv.add_argument("--tool", required=True)
    inv.add_argument("--action", default="inspect")
    inv.add_argument("--args", default="{}")
    pln = sub.add_parser("plan")
    pln.add_argument("--mission", required=True)

    args = parser.parse_args(argv)
    rt = KratosRuntime()
    if args.command == "catalog":
        print(json.dumps({"count": len(KRATOS_REPOS), "repos": [asdict(r) for r in KRATOS_REPOS]}, indent=2))
        return 0
    if args.command == "tools":
        print(json.dumps({"count": len(KRATOS_REPOS), "tools": rt.export_mcp_tools()}, indent=2))
        return 0
    if args.command == "invoke":
        res = rt.invoke(args.tool, action=args.action, params=json.loads(args.args), dry_run=True)
        print(json.dumps(res, indent=2))
        return 0 if res["ok"] else 2
    if args.command == "plan":
        print(json.dumps(rt.plan_mission(args.mission), indent=2))
        return 0
    if args.command == "mcp":
        _serve_mcp(rt)
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
