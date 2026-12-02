#!/bin/sh
set -eu
status=/run/rental-mobile
mkdir -p "$status" /var/run/tailscale
rm -f "$status/ready" "$status/status.json" "$status/login"
tailscaled --tun=userspace-networking --statedir=/var/lib/tailscale &
daemon=$!
trap 'kill "$daemon" 2>/dev/null || true; wait "$daemon" || true; exit 0' TERM INT
while [ ! -S /var/run/tailscale/tailscaled.sock ]; do kill -0 "$daemon"; sleep 1; done
start_login() {
    tailscale up --hostname=ps5-rental --accept-dns=false > "$status/login" 2>&1 &
    login_pid=$!
}
start_login
while kill -0 "$daemon" 2>/dev/null; do
    tailscale status --json --peers=false > "$status/status.tmp" 2>/dev/null || true
    mv -f "$status/status.tmp" "$status/status.json"
    if tailscale ip -4 >/dev/null 2>&1 && grep -q '"BackendState": "Running"' "$status/status.json"; then
        if [ ! -f "$status/ready" ]; then
            if tailscale serve --bg --yes --http=80 unix:/run/rental-proxy/desk.sock; then touch "$status/ready"; fi
        fi
    else
        rm -f "$status/ready"
        if ! kill -0 "$login_pid" 2>/dev/null; then start_login; fi
    fi
    sleep 5 &
    wait $! || true
done
wait "$daemon"
