import json
import os
import statistics
import sys
import tempfile
import time

CALLS = (
    ("connectors.catalog", {}),
    ("mcp.catalog", {}),
    ("mcp.servers.list", {}),
    ("skills.manage", {"action": "list"}),
)


def main(rounds: int) -> None:
    home = tempfile.mkdtemp(prefix="connect-catalog-timing-")
    os.makedirs(os.path.join(home, "profiles", "work"))
    os.environ["HERMES_HOME"] = home
    from tui_gateway import server

    totals = []
    colds = []
    for method, extra in CALLS:
        handler = server._methods[method]
        params = {"profile": "work", **extra}
        started = time.perf_counter()
        reply = handler(1, params)
        cold = (time.perf_counter() - started) * 1000
        colds.append(cold)
        samples = []
        for _ in range(rounds):
            started = time.perf_counter()
            handler(1, params)
            samples.append((time.perf_counter() - started) * 1000)
        warm = statistics.median(samples)
        totals.append(warm)
        size = len(json.dumps(reply.get("result", reply), default=str))
        print(f"{method:20s} cold {cold:8.1f} ms  warm median {warm:8.2f} ms  {size:7d} bytes")
    print(f"{'sum of four calls':20s} cold {sum(colds):8.1f} ms  warm median {sum(totals):8.2f} ms")


if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 15)
