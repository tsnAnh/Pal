from __future__ import annotations

import argparse
import asyncio
import sys
import time

from hermes_cli.gateway_client import GatewayClientError, connect_gateway

SETTLE_S = 2.0
WATCHED_EVENTS = ("sessions.changed", "skills.changed")


async def attach(hold: bool, listen: bool = False) -> None:
    async with connect_gateway() as client:
        if listen:
            print("READY", flush=True)
            while True:
                frame = await client.events.get()
                if isinstance(frame, dict) and frame.get("method") == "event":
                    kind = (frame.get("params") or {}).get("type")
                    if kind in WATCHED_EVENTS:
                        print(f"EVENT {kind} {time.time()}", flush=True)
        if hold:
            await asyncio.Event().wait()
        await asyncio.sleep(SETTLE_S)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Attach one real client to the gateway of $HERMES_HOME.")
    parser.add_argument("--hold", action="store_true", help="stay attached until killed")
    parser.add_argument("--listen", action="store_true", help="print the arrival time of sessions.changed and skills.changed")
    args = parser.parse_args(argv)
    try:
        asyncio.run(attach(args.hold, args.listen))
    except GatewayClientError as exc:
        print(f"attach failed: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
