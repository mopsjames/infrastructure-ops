#!/bin/bash
# Zabbix mobile app: install and configure the bridge adapter on the Zabbix server.
#
# Usage, as root on the Zabbix server (Debian/Ubuntu with the Zabbix 8.0 repository):
#   ACCEPT_EULA=<version> ZABBIX_TOKEN_FILE=/root/.zabbix-token bash setup-adapter.sh
#
#   ACCEPT_EULA        Required. The adapter won't start until the Zabbix Mobile Application EULA
#                      is accepted. Read it first (`zabbix_bridge_adapter license show`), then pass
#                      the version it shows. Passing it records your acceptance.
#   ZABBIX_TOKEN_FILE  File holding an API token that can read settings (to get the server ID).
#   ZABBIX_API_URL     Default http://127.0.0.1/api_jsonrpc.php (the local frontend).
#
# Safe to re-run. The adapter listens on loopback only and forwards only the package's default,
# minimal list of API methods. Enrolling sends your server ID to Zabbix's hosted relay.
set -euo pipefail

: "${ACCEPT_EULA:?set ACCEPT_EULA to the EULA version you have read and accept}"
: "${ZABBIX_TOKEN_FILE:?set ZABBIX_TOKEN_FILE to a file holding a Zabbix API token}"
API=${ZABBIX_API_URL:-http://127.0.0.1/api_jsonrpc.php}
LISTEN_PORT=${LISTEN_PORT:-10054}
HEALTH_PORT=${HEALTH_PORT:-10055}

dpkg -s zabbix-bridge-adapter >/dev/null 2>&1 || DEBIAN_FRONTEND=noninteractive apt-get install -y -q zabbix-bridge-adapter

serverid=$(curl -fsS "$API" -H 'Content-Type: application/json-rpc' \
    -H "Authorization: Bearer $(tr -d '[:space:]' < "$ZABBIX_TOKEN_FILE")" \
    -d '{"jsonrpc":"2.0","method":"settings.get","params":{"output":["serverid"]},"id":1}' |
    python3 -c 'import json,sys; print(json.load(sys.stdin)["result"]["serverid"])')
[ -n "$serverid" ] || { echo "could not read the server ID from the API" >&2; exit 1; }

case "$API" in https://*) tls=required ;; *) tls=disabled ;; esac
cat > /etc/zabbix/zabbix_bridge_adapter.d/90-local.conf <<CONF
# Local overrides (setup-adapter.sh). Values here take precedence over 50-setup.conf.
ZabbixAPIURL=$API
ZabbixAPITLSConnect=$tls
ServerId=$serverid
ListenIP=127.0.0.1
ListenPort=$LISTEN_PORT
ListenHealthPort=$HEALTH_PORT
CONF

# Run as the service user: a record written by root (mode 600) can't be read by the service,
# which then refuses to start with "EULA acceptance is required".
ba() { runuser -u zabbix-bridge-adapter -- zabbix_bridge_adapter "$@"; }
rec=/var/lib/zabbix-bridge-adapter/eula-acceptance.jsonl
[ -e "$rec" ] && chown zabbix-bridge-adapter:zabbix-bridge-adapter "$rec"
ba license status 2>/dev/null | grep -q "$ACCEPT_EULA" ||
    ba license accept --non-interactive --version "$ACCEPT_EULA"
ba -T

systemctl enable --now zabbix-bridge-adapter
systemctl restart zabbix-bridge-adapter

conf=/etc/zabbix/zabbix_server.d/bridge-adapter.conf
want="BridgeAdapterURL=http://127.0.0.1:$LISTEN_PORT/rpc"
if ! grep -qx "$want" "$conf" 2>/dev/null; then
    printf '# setup-adapter.sh\n%s\n' "$want" > "$conf"
    systemctl restart zabbix-server
    echo "zabbix-server restarted with $want"
fi

for i in $(seq 1 12); do
    curl -fsS "http://127.0.0.1:$HEALTH_PORT/ready" 2>/dev/null | grep -q '"ready":true' && {
        echo "adapter ready"; exit 0; }
    sleep 5
done
echo "adapter not ready after 60 s; see /var/log/zabbix-bridge-adapter/" >&2
exit 1
