from __future__ import annotations

import argparse
import asyncio
import sys

from hermes_cli.gateway_client import GatewayClientError, connect_gateway

SETTLE_S = 2.0


async def attach(hold: bool) -> None:
    async with connect_gateway():
        if hold:
            await asyncio.Event().wait()
        await asyncio.sleep(SETTLE_S)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Attach one real client to the gateway of $HERMES_HOME.")
    parser.add_argument("--hold", action="store_true", help="stay attached until killed")
    args = parser.parse_args(argv)
    try:
        asyncio.run(attach(args.hold))
    except GatewayClientError as exc:
        print(f"attach failed: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
