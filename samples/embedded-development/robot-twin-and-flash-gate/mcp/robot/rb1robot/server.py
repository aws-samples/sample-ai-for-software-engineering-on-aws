# SPDX-License-Identifier: MIT-0
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
"""The `robot` MCP server over stdio. Each tool forwards to RobotService, which holds every guardrail.

    python -I -m rb1robot --config /srv/rb1-robot/config.toml --role developer

The role comes from the command line that the agent configuration sets, never from a request. A call to an unknown
tool or with an argument a tool does not take is refused and audited before the SDK sees it.
"""

import argparse
import sys

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.shared.exceptions import MCPError

from .core import ConfigError, Refused, RobotService, end_on_exit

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
            if not isinstance(args, dict) or RobotService.malformed(name, args):
                try:
                    service.call(name, **(args if isinstance(args, dict) else {"arguments": args}))
                except Refused as e:
                    raise MCPError(INVALID_PARAMS, f"refused: {e}") from None
                except Exception:  # noqa: BLE001 - RobotService.call has audited it
                    raise MCPError(INVALID_PARAMS, "refused: malformed call") from None
                raise MCPError(INVALID_PARAMS, "refused: malformed call")
        return await call_next(ctx)
    return screen


def make_server(service):
    server = MCPServer(
        name="robot",
        instructions=("The RB-1 robot on the bench: read its state and the action record, hold the lease, power the "
                      "emulated board, and request a flash of an image the build server signed or a test move. A "
                      "request waits for a person at the operator console; this server cannot approve it, set the "
                      "robot's state, turn the motion switch on or recover the robot."),
        middleware=[make_screen(service)],
    )

    def guarded(tool, /, **args):
        try:
            return service.call(tool, **args)
        except Refused as e:
            raise ToolError(f"refused: {e}") from None
        except RuntimeError as e:
            raise ToolError(str(e)) from None

    @server.tool(description="The robot (battery, moving, on its stand, a person present, the motion switch, the "
                             "running image), the target state, the lease and the pending requests. Observe tier.")
    def state() -> dict:
        return guarded("state")

    @server.tool(description="The last entries of the bench's action record. count: 1 to 200 (default 20). Observe.")
    def read_records(count: str = "20") -> dict:
        return guarded("read_records", count=count)

    @server.tool(description="Acquire or release the lease: one session holds the robot at a time. The token stays "
                             "with the server. action: acquire or release. Test-move or persistent-write tier.")
    def lease(action: str) -> dict:
        return guarded("lease", action=action)

    @server.tool(description="Start or stop the emulated board (needs the lease; the motion switch is off after every "
                             "start). state: on or off. Test-move or persistent-write tier.")
    def power(state: str) -> dict:
        return guarded("power", state=state)

    @server.tool(description="Request a flash of the image the build server signed with this sequence number. The "
                             "flash gate checks the manifest, the check results, the sequence rule and the physical "
                             "gate, then waits for a person at the operator console. Returns the pending request or "
                             "the refusal. Needs the lease. Persistent-write tier.")
    def request_flash(sequence: str) -> dict:
        return guarded("request_flash", sequence=sequence)

    @server.tool(description="Request a test move of the running image: speed_mm_s (default 100), turn_decideg_s "
                             "(default 0), seconds (default 1), within the server's limits. Needs the lease, a "
                             "person's approval at the operator console, the motion switch on, the robot on its stand "
                             "and a person present. Test-move tier.")
    def request_move(speed_mm_s: str = "100", turn_decideg_s: str = "0", seconds: str = "1") -> dict:
        return guarded("request_move", speed_mm_s=speed_mm_s, turn_decideg_s=turn_decideg_s, seconds=seconds)

    @server.tool(description="How a request of this session stands: waiting (pending or approved), done (with the "
                             "gate's record), refused, expired or failed. Observe tier.")
    def read_request(request_id: str) -> dict:
        return guarded("read_request", request_id=request_id)

    return server


def main(argv=None):
    p = argparse.ArgumentParser(prog="rb1robot")
    p.add_argument("--config", required=True)
    p.add_argument("--role", required=True)
    args = p.parse_args(argv)
    try:
        service = RobotService(args.config, args.role)
    except ConfigError as e:
        print(f"rb1robot: {e}", file=sys.stderr)
        return 2
    end_on_exit(service)  # a session that ends ends its requests and gives the lease back
    make_server(service).run("stdio")
    return 0
