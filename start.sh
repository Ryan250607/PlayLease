#!/bin/sh
set -eu
cd "$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)"

lan_ip=""
if [ "$(uname -s)" = "Darwin" ]; then
    # Prefer Wi-Fi even when the default route belongs to a VPN.
    wifi_device="$(networksetup -listallhardwareports 2>/dev/null | awk '/Hardware Port: (Wi-Fi|AirPort)/ {getline; print $2; exit}')"
    if [ -n "$wifi_device" ]; then
        lan_ip="$(ipconfig getifaddr "$wifi_device" 2>/dev/null || true)"
    fi
    if [ -z "$lan_ip" ]; then
        route_device="$(route -n get default 2>/dev/null | awk '/interface:/ {print $2; exit}')"
        if [ -n "$route_device" ]; then lan_ip="$(ipconfig getifaddr "$route_device" 2>/dev/null || true)"; fi
    fi
elif command -v ip >/dev/null 2>&1; then
    lan_ip="$(ip -4 route get 1.1.1.1 2>/dev/null | awk '{for(i=1;i<=NF;i++)if($i=="src"){print $(i+1);exit}}')"
fi

export PLAYLEASE_LAN_IP="$lan_ip"
docker compose up -d --build --wait --wait-timeout 60
printf '\n电脑访问：http://127.0.0.1:5185/\n'
if [ -n "$lan_ip" ]; then
    printf 'Wi-Fi IPv4：%s\n同 Wi-Fi 手机访问：http://%s:5185/\n' "$lan_ip" "$lan_ip"
else
    printf '未检测到 IPv4 地址，请连接 Wi-Fi 后重新运行启动脚本。\n'
fi
