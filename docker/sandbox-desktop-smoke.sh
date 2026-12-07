#!/usr/bin/env bash
# Smoke test for the sandbox desktop image: what a terminal backend needs from it.
#
#   docker/sandbox-desktop-smoke.sh <image>
#
# Proves, as the unprivileged `pn` user the gateway will exec desktop processes as:
#   1. every binary tools/bot_desktop/launcher.sh and computer_use look for exists
#   2. the real launcher.sh brings up Xvnc + Xfce and publishes its env file
#   3. the RFB socket answers the protocol handshake when relayed over `docker exec -i`
#      stdio, which is exactly how the gateway bridge will reach it
#   4. headed Chromium exposes its tab privately and Cua Driver sees it on that same display
set -euo pipefail

IMAGE="${1:?usage: sandbox-desktop-smoke.sh <image>}"
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SANDBOX_TMPFS=/tmp:rw,nosuid,size=512m # no-tmp: ok — mirrors DockerEnvironment's guest tmpfs mount
CONTAINER=$(docker run -d --init --network none --memory=4g --pids-limit=2048 --shm-size=1g \
  --cap-drop ALL --cap-add DAC_OVERRIDE --cap-add CHOWN --cap-add FOWNER --cap-add SETUID --cap-add SETGID \
  --security-opt no-new-privileges --tmpfs "$SANDBOX_TMPFS" --tmpfs /run:rw,noexec,nosuid,size=64m \
  --tmpfs /var/tmp:rw,noexec,nosuid,size=256m -e CUA_DRIVER_RS_TELEMETRY_ENABLED=0 "$IMAGE" sleep infinity)
trap 'docker rm -f "$CONTAINER" >/dev/null 2>&1 || true' EXIT

echo "== 1. binaries (as pn)"
docker exec -u pn "$CONTAINER" bash -c '
  set -e
  for b in Xvnc xfwm4 xfce4-panel xfdesktop xfsettingsd dbus-run-session xauth xdpyinfo xprop \
           xfce4-terminal cua-driver jq rg fd tmux rsync sudo python3 node; do
    command -v "$b" >/dev/null || { echo "missing: $b"; exit 1; }
  done
  cua-driver --version
  ls /opt/playwright/chromium-*/chrome-linux*/chrome >/dev/null || { echo "missing headed chromium"; exit 1; }
  python3 -c "from PIL import ImageGrab"  # the Screen pane thumbnail is grabbed inside the sandbox
  # an ssh login session (pam_env) must find the browser the way docker exec does
  env -i bash -c ". <(sed s/^/export\\ / /etc/environment); [ \"\$PLAYWRIGHT_BROWSERS_PATH\" = /opt/playwright ]"
  [ "$(id -u)" = 1000 ]'

echo "== 2. launcher.sh publishes a display"
RUN_DIR=$(docker exec -u pn "$CONTAINER" mktemp -d)
docker cp "$HERE/tools/bot_desktop/launcher.sh" "$CONTAINER:$RUN_DIR/launcher.sh"
docker cp "$HERE/tools/bot_desktop/wallpaper.png" "$CONTAINER:$RUN_DIR/wallpaper.png"
docker exec -u pn -w "$RUN_DIR" -d "$CONTAINER" bash -c '
  HERMES_BD_PROFILE=smoke HERMES_BD_DISPLAY_NUM=20 HERMES_BD_SOCKET="$PWD/rfb.sock" \
  HERMES_BD_XAUTH="$PWD/Xauthority" HERMES_BD_ENV_FILE="$PWD/env" HERMES_BD_CONFIG_HOME="$PWD/xdg" \
  HERMES_BD_WALLPAPER="$PWD/wallpaper.png" bash launcher.sh >launcher.log 2>&1'
for _ in $(seq 1 60); do
  docker exec -u pn -w "$RUN_DIR" "$CONTAINER" test -S rfb.sock -a -f env 2>/dev/null && break
  sleep 0.5
done
docker exec -u pn -w "$RUN_DIR" "$CONTAINER" bash -c '
  set -e
  grep -q "^DISPLAY=:20$" env
  [ "$(pgrep -c -f "xfwm4|xfce4-panel|xfdesktop")" -ge 3 ]
  [ "$(stat -c %a rfb.sock)" = 600 ]
  [ "$(find /tmp/.X11-unix -type s | wc -l)" = 1 ] # no-tmp: ok — X11 defines this guest socket path
  ! pgrep -x cua-spacesd' || { docker exec -w "$RUN_DIR" "$CONTAINER" cat launcher.log; exit 1; }

echo "== 3. RFB handshake over docker exec -i stdio"
python3 - "$CONTAINER" "$RUN_DIR" <<'EOF'
import subprocess, sys
relay = ("import socket,os,threading\n"
         "s=socket.socket(socket.AF_UNIX);s.connect('rfb.sock')\n"
         "def up():\n"
         "  while True:\n"
         "    d=os.read(0,65536)\n"
         "    if not d: break\n"
         "    s.sendall(d)\n"
         "threading.Thread(target=up,daemon=True).start()\n"
         "while True:\n"
         "  d=s.recv(65536)\n"
         "  if not d: break\n"
         "  os.write(1,d)\n")
probe = subprocess.run(["docker", "exec", "-i", "-u", "pn", "-w", sys.argv[2], sys.argv[1],
                        "timeout", "8", "python3", "-c", relay],
                       input=b"RFB 003.008\n", capture_output=True, timeout=10)
assert probe.stdout.startswith(b"RFB 003.008\n") and len(probe.stdout) > 12, probe
types = list(probe.stdout[13:13 + probe.stdout[12]])
assert 1 in types, types  # None: the bridge authenticates, Xvnc trusts its 0600 socket
print("   RFB 3.8, security types", types)
EOF

echo "== 4. headed Chromium opens on the display"
# Docker's default seccomp profile denies unprivileged user namespaces, so Chromium's own
# layer-2 sandbox cannot start in any container; the container is the sandbox. The gateway's
# launcher already injects this (tools/browser_launcher.needs_chromium_sandbox_bypass).
docker exec -u pn -w "$RUN_DIR" "$CONTAINER" bash -c '
  set -e; set -a; . ./env; set +a
  chrome=$(ls /opt/playwright/chromium-*/chrome-linux*/chrome | head -1)
  timeout 90 "$chrome" --no-sandbox --disable-dev-shm-usage --no-first-run --disable-gpu \
      --remote-debugging-port=0 --user-data-dir="$PWD/chrome" \
      "data:text/html,<title>HermesSandboxSmoke</title>" >chrome.log 2>&1 &
  for _ in $(seq 1 60); do
    for w in $(xprop -root _NET_CLIENT_LIST 2>/dev/null | grep -o "0x[0-9a-f]*"); do
      xprop -id "$w" _NET_WM_NAME 2>/dev/null | grep -q HermesSandboxSmoke && exit 0
    done
    sleep 0.5
  done
  cat chrome.log; exit 1'
docker exec -i -u pn -w "$RUN_DIR" "$CONTAINER" bash -ec 'set -a; . ./env; set +a; timeout 35 python3 -' <<'EOF'
import json
import subprocess
from pathlib import Path
from urllib.request import urlopen

title = "HermesSandboxSmoke"
port = int(Path("chrome/DevToolsActivePort").read_text().splitlines()[0])
with urlopen(f"http://127.0.0.1:{port}/json/list", timeout=5) as response:
    tabs = json.load(response)
assert any(tab.get("title") == title for tab in tabs), tabs

with subprocess.Popen(["cua-driver", "mcp", "--no-overlay"], stdin=subprocess.PIPE,
                      stdout=subprocess.PIPE, text=True) as driver:
    def send(method, params=None, request_id=None):
        message = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            message["params"] = params
        if request_id is not None:
            message["id"] = request_id
        driver.stdin.write(json.dumps(message) + "\n")
        driver.stdin.flush()
        if request_id is not None:
            for line in driver.stdout:
                response = json.loads(line)
                if response.get("id") == request_id:
                    assert "result" in response, response
                    return response["result"]
            raise RuntimeError(f"Cua Driver closed before answering {method}")

    try:
        send("initialize", {"protocolVersion": "2025-03-26", "capabilities": {},
                            "clientInfo": {"name": "sandbox-smoke", "version": "1"}}, 1)
        send("notifications/initialized")
        windows = send("tools/call", {"name": "list_windows", "arguments": {}}, 2)
        assert not windows.get("isError") and title in json.dumps(windows), windows
    finally:
        driver.terminate()
EOF
echo "OK: $IMAGE"
