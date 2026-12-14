# SPDX-License-Identifier: MIT-0
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
"""The `twin` MCP server over stdio. Each tool forwards to TwinService, which holds every guardrail.

    python -I -m rb1twin --config /srv/rb1-twin/config.toml --role developer

The role comes from the command line that the agent configuration sets, never from a request. A call to an unknown
tool or with an argument a tool does not take is refused and audited before the SDK sees it.
"""

import argparse
import sys

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.shared.exceptions import MCPError

from .core import ConfigError, Refused, TwinService

INVALID_PARAMS = -32602


def make_screen(service):
    async def screen(ctx, call_next):
        """Refuses and audits the calls the SDK would otherwise reject before a tool function sees them."""
        if ctx.method == "tools/call":
            try:
                params = dict(ctx.params or {})
            except (TypeError, ValueError):
                params = {}
            name, args = params.get("name"), params.get("arguments")
            args = {} if args is None else args
            if not isinstance(args, dict) or TwinService.malformed(name, args):
                try:
                    service.call(name, **(args if isinstance(args, dict) else {"arguments": args}))
                except Refused as e:
                    raise MCPError(INVALID_PARAMS, f"refused: {e}") from None
                except Exception:  # noqa: BLE001 - TwinService.call has audited it
                    raise MCPError(INVALID_PARAMS, "refused: malformed call") from None
                raise MCPError(INVALID_PARAMS, "refused: malformed call")
        return await call_next(ctx)
    return screen


def make_server(service):
    server = MCPServer(
        name="twin",
        instructions=("The RB-1 twin: the frozen push tests with the firmware's host build in the loop, and the "
                      "fidelity check against the recorded pushes, on the build the build server's checks recorded. "
                      "Results are simulation, never device results. No tool takes a test file, a seed or a path."),
        middleware=[make_screen(service)],
    )

    def guarded(tool, /, **args):
        try:
            return service.call(tool, **args)
        except Refused as e:
            raise ToolError(f"refused: {e}") from None
        except RuntimeError as e:
            raise ToolError(str(e)) from None

    @server.tool(description="Run the frozen push tests (every point and seed of knowledge/tests/push-tests.yaml, at "
                             "the rated impulse the server is configured with) on the twin library checks/build.sh "
                             "recorded. Returns the twin version, the verdict and the failures. Controlled write.")
    def run_push_tests() -> dict:
        return guarded("run_push_tests")

    @server.tool(description="The last push test run: its summary and the result of each point and seed. Read-only.")
    def read_push_results() -> dict:
        return guarded("read_push_results")

    @server.tool(description="The trace of one test point and seed of the last push test run, as CSV with its fields. "
                             "Read-only.")
    def read_trace(point: str, seed: str) -> dict:
        return guarded("read_trace", point=point, seed=seed)

    @server.tool(description="Run the fidelity check: the twin replays the recorded pushes, which only this check "
                             "reads. Returns its verdict (0 PASS, 1 FAIL, 3 BLOCKED) and the twin version. Controlled "
                             "write.")
    def run_fidelity() -> dict:
        return guarded("run_fidelity")

    @server.tool(description="The last fidelity result and the tail of its log. Read-only.")
    def read_fidelity() -> dict:
        return guarded("read_fidelity")

    return server


def main(argv=None):
    p = argparse.ArgumentParser(prog="rb1twin")
    p.add_argument("--config", required=True)
    p.add_argument("--role", required=True)
    args = p.parse_args(argv)
    try:
        service = TwinService(args.config, args.role)
    except ConfigError as e:
        print(f"rb1twin: {e}", file=sys.stderr)
        return 2
    make_server(service).run("stdio")
    return 0
