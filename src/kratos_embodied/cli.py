"""CLI and resilient JSON-RPC stdio MCP for Kratos's simulation workbench."""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path

from . import __version__
from .catalog import KRATOS_REPOS
from .operations import OP_SCHEMAS, Operations
from .runtime import KratosRuntime


def _serve_mcp(rt: KratosRuntime, ops: Operations | None = None) -> None:
    ops = ops or Operations(rt)
    tools = (
        [
            {
                "name": "kratos_plan_mission",
                "description": "Assemble a heuristic planning report from bundled source assets; does not dispatch commands.",
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "mission": {"type": "string"},
                        "scenario": {"type": "string"},
                    },
                    "required": ["mission"],
                },
            },
            {
                "name": "kratos_build_cop",
                "description": "Read a Panopticon scenario and inspect adjudication source; does not run the engines.",
                "inputSchema": {
                    "type": "object",
                    "properties": {"scenario": {"type": "string"}},
                },
            },
        ]
        + rt.export_mcp_tools()
        + ops.tools()
    )
    while True:
        line = sys.stdin.readline(131073)
        if not line:
            break
        if not line.strip():
            continue
        req_id = None
        try:
            if len(line) > 131072:
                raise ValueError("Request exceeds 128 KB")
            req = json.loads(line)
            if (
                not isinstance(req, dict)
                or req.get("jsonrpc") != "2.0"
                or not isinstance(req.get("method"), str)
            ):
                raise ValueError("Invalid JSON-RPC request")
            req_id = req.get("id")
            if "id" not in req:
                continue
            if not isinstance(req_id, (str, int, type(None))) or isinstance(
                req_id, bool
            ):
                req_id = None
                raise ValueError("Invalid request id")
            method, params = req["method"], req.get("params", {})
            if not isinstance(params, dict):
                raise ValueError("params must be an object")
            if method == "initialize":
                result = {
                    "protocolVersion": "2024-11-05",
                    "serverInfo": {"name": "kratos-embodied", "version": __version__},
                    "capabilities": {"tools": {}},
                }
            elif method == "ping":
                result = {}
            elif method == "tools/list":
                result = {"tools": tools}
            elif method == "tools/call":
                name, args = params.get("name"), params.get("arguments", {})
                if not isinstance(name, str) or not isinstance(args, dict):
                    raise ValueError("Tool name and object arguments required")
                if name == "kratos_plan_mission":
                    if (
                        not isinstance(args.get("mission"), str)
                        or not args["mission"].strip()
                    ):
                        raise ValueError("mission must be a nonempty string")
                    out = rt.plan_mission(
                        args["mission"],
                        scenario=args.get("scenario", "default_scenario"),
                    )
                elif name == "kratos_build_cop":
                    out = rt.build_cop(
                        scenario=args.get("scenario", "default_scenario")
                    )
                elif name in {tool["name"] for tool in ops.tools()}:
                    out = ops.call(name.removeprefix("kratos_"), args)
                else:
                    if set(args) - {"action", "params", "dry_run"}:
                        raise ValueError("Unknown repository tool arguments")
                    out = rt.invoke(
                        name,
                        action=args.get("action", "inspect"),
                        params=args.get("params"),
                        dry_run=args.get("dry_run", True),
                    )
                result = {
                    "content": [
                        {
                            "type": "text",
                            "text": json.dumps(out, indent=2, allow_nan=False),
                        }
                    ]
                }
            else:
                resp = {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "error": {"code": -32601, "message": "Method not found"},
                }
                sys.stdout.write(json.dumps(resp) + "\n")
                sys.stdout.flush()
                continue
            resp = {"jsonrpc": "2.0", "id": req_id, "result": result}
        except json.JSONDecodeError:
            resp = {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32700, "message": "Invalid JSON"},
            }
        except (ValueError, TypeError, KeyError, OSError) as exc:
            resp = {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32602, "message": str(exc)},
            }
        sys.stdout.write(json.dumps(resp, allow_nan=False) + "\n")
        sys.stdout.flush()
        if len(line) > 131072:
            break


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="kratos",
        description="Kratos source workbench and isolated mission simulator",
    )
    parser.add_argument(
        "--data-dir",
        type=Path,
        help="Mission SQLite directory (default: ~/.kratos or KRATOS_DATA_DIR)",
    )
    parser.add_argument("--version", action="version", version=__version__)
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("catalog", "tools", "mcp", "doctor"):
        sub.add_parser(name)
    principal = sub.add_parser(
        "token-create", help="Offline hashed HTTP service-principal creation"
    )
    principal.add_argument("--file", type=Path, required=True)
    principal.add_argument("--subject", required=True)
    principal.add_argument(
        "--role", choices=["viewer", "operator", "admin"], required=True
    )
    serve = sub.add_parser("serve", help="Start token-protected simulation dashboard")
    serve.add_argument("--host", default="0.0.0.0")
    serve.add_argument("--port", type=int, default=8080)
    cop = sub.add_parser("cop")
    cop.add_argument("--scenario", default="default_scenario")
    inv = sub.add_parser("invoke")
    inv.add_argument("--tool", required=True)
    inv.add_argument("--action", default="inspect")
    inv.add_argument("--args", default="{}")
    pln = sub.add_parser("plan")
    pln.add_argument("--mission", required=True)
    pln.add_argument("--scenario", default="default_scenario")
    operation = sub.add_parser(
        "op", help="Call a validated simulation/workbench operation"
    )
    operation.add_argument("name", choices=list(OP_SCHEMAS))
    operation.add_argument("--args", default="{}", help="JSON arguments")
    operation.add_argument(
        "--file", type=Path, help="Read operation arguments from JSON file"
    )
    args = parser.parse_args(argv)
    try:
        rt = KratosRuntime()
        if args.command == "token-create":
            from .security import create_principal

            print(
                json.dumps(
                    create_principal(args.file, args.subject, args.role), indent=2
                )
            )
            return 0
        if args.command == "catalog":
            out = {
                "count": len(KRATOS_REPOS),
                "repos": [asdict(r) for r in KRATOS_REPOS],
            }
        elif args.command == "cop":
            out = rt.build_cop(scenario=args.scenario)
        elif args.command == "invoke":
            out = rt.invoke(
                args.tool,
                action=args.action,
                params=json.loads(args.args),
                dry_run=True,
            )
        elif args.command == "plan":
            out = rt.plan_mission(args.mission, scenario=args.scenario)
        else:
            ops = Operations(rt, args.data_dir)
            if args.command == "tools":
                tools = rt.export_mcp_tools() + ops.tools()
                out = {
                    "count": len(tools),
                    "tools": tools,
                    "note": "MCP also includes kratos_plan_mission and kratos_build_cop",
                }
            elif args.command == "doctor":
                out = ops.call("doctor")
            elif args.command == "op":
                if args.file and args.file.stat().st_size > 131072:
                    raise ValueError("Argument file exceeds 128 KB")
                raw = args.file.read_text() if args.file else args.args
                out = ops.call(args.name, json.loads(raw))
            elif args.command == "mcp":
                _serve_mcp(rt, ops)
                return 0
            elif args.command == "serve":
                from .server import serve_dashboard

                serve_dashboard(ops, args.host, args.port)
                return 0
            else:
                return 1
        print(json.dumps(out, indent=2, allow_nan=False))
        return 2 if isinstance(out, dict) and out.get("ok") is False else 0
    except (ValueError, TypeError, KeyError, OSError) as exc:
        print(json.dumps({"error": str(exc)}), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
