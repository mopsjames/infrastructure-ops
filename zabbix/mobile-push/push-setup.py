#!/usr/bin/env python3
"""Rate-limited push notifications for the Zabbix mobile app, plus a health check for the adapter.

Usage (after setup-adapter.sh), anywhere that can reach the Zabbix API:
  ZABBIX_TOKEN_FILE=~/.zabbix-token python3 push-setup.py [--user Admin] [--min-severity 3]
                                                          [--server-host "Zabbix server"]
  ZABBIX_API_URL  default http://127.0.0.1/api_jsonrpc.php
  --user          the Zabbix user the app signs in with (default Admin)
  --min-severity  0-5, lowest severity to push (default 3, Average)
  --server-host   host that gets the adapter health item (default "Zabbix server"); the item
                  polls http://127.0.0.1:10055/ready, so this host's poller must run on the
                  adapter's machine (true for the stock "Zabbix server" host)
Safe to re-run.

Rate limits (Zabbix itself caps push at 500 a day per bridge adapter):
  - Media type "Push notification": enabled, one session at a time.
  - User media: sendto "*" (all the user's registered devices), --min-severity and above.
  - Action "Push: problems": --min-severity and above, one message per problem (no repeats),
    one when it resolves; problems suppressed by maintenance send nothing.
  - The stock action "Report problems to Zabbix administrators" sends through *all* of a
    user's media (media type 0), so it would push a second copy of everything. Its problem
    step is pinned to the Email media type.
"""
import argparse
import json
import os
import urllib.request

ap = argparse.ArgumentParser()
ap.add_argument("--user", default="Admin")
ap.add_argument("--min-severity", type=int, default=3, choices=range(6))
ap.add_argument("--server-host", default="Zabbix server")
args = ap.parse_args()

API = os.environ.get("ZABBIX_API_URL", "http://127.0.0.1/api_jsonrpc.php")
TOKEN = open(os.path.expanduser(os.environ["ZABBIX_TOKEN_FILE"])).read().strip()
USER = args.user
ACTION = "Push: problems"
MIN_SEV = args.min_severity
SEV_MASK = sum(1 << s for s in range(MIN_SEV, 6))


def api(method, params):
    body = json.dumps({"jsonrpc": "2.0", "method": method, "params": params, "id": 1}).encode()
    req = urllib.request.Request(API, body, {"Content-Type": "application/json-rpc",
                                             "Authorization": f"Bearer {TOKEN}"})
    with urllib.request.urlopen(req, timeout=30) as r:
        out = json.load(r)
    if "error" in out:
        raise SystemExit(f"{method}: {out['error']}")
    return out["result"]


mt = api("mediatype.get", {"filter": {"type": 5}, "output": ["mediatypeid", "name"]})
if not mt:
    raise SystemExit("no push notification media type")
mtid = mt[0]["mediatypeid"]
api("mediatype.update", {"mediatypeid": mtid, "status": 0, "maxsessions": 1})
print(f"media type {mt[0]['name']}: enabled, 1 session")

u = api("user.get", {"filter": {"username": [USER]}, "output": ["userid"],
                     "selectMedias": ["mediatypeid", "sendto", "active", "severity", "period"]})
if not u:
    raise SystemExit(f"no user {USER}")
medias = [m for m in u[0]["medias"] if m["mediatypeid"] != mtid]
medias.append({"mediatypeid": mtid, "sendto": ["*"], "active": 0, "severity": SEV_MASK,
               "period": "1-7,00:00-24:00"})
api("user.update", {"userid": u[0]["userid"], "medias": medias})
print(f"user {USER}: push media, severity {MIN_SEV} and above")

action = {
    "name": ACTION, "eventsource": 0, "status": 0, "esc_period": "1h",
    "pause_suppressed": 1,
    "filter": {"evaltype": 0, "conditions": [
        {"conditiontype": 4, "operator": 5, "value": str(MIN_SEV)}]},   # severity >= MIN_SEV
    "operations": [{"operationtype": 0, "esc_step_from": 1, "esc_step_to": 1,
                    "opmessage": {"default_msg": 1, "mediatypeid": mtid},
                    "opmessage_usr": [{"userid": u[0]["userid"]}]}],
    "recovery_operations": [{"operationtype": 0,
                             "opmessage": {"default_msg": 1, "mediatypeid": mtid},
                             "opmessage_usr": [{"userid": u[0]["userid"]}]}],
}
a = api("action.get", {"filter": {"name": [ACTION], "eventsource": 0}, "output": ["actionid"]})
if a:
    action.pop("eventsource")
    api("action.update", {"actionid": a[0]["actionid"], **action})
    print(f"action {ACTION}: updated")
else:
    api("action.create", action)
    print(f"action {ACTION}: created")

# Its recovery step ("notify all involved", type 11) has no media type of its own; it goes to
# whoever got the problem message, so pinning the problem step is enough.
stock = api("action.get", {"filter": {"name": ["Report problems to Zabbix administrators"]},
                           "output": ["actionid"], "selectOperations": "extend"})
if stock:
    ops = stock[0]["operations"]
    changed = False
    for op in ops:
        for k in ("operationid", "actionid", "evaltype"):
            op.pop(k, None)
        msg = op.get("opmessage")
        if op["operationtype"] == "0" and msg:
            if msg.get("mediatypeid") == "0":
                msg["mediatypeid"] = "1"   # Email
                changed = True
            if msg.get("default_msg") == "1":
                op["opmessage"] = {k: msg[k] for k in ("default_msg", "mediatypeid")}
        for key in ("opmessage_grp", "opmessage_usr"):
            for x in op.get(key, []):
                x.pop("operationid", None)
    if changed:
        api("action.update", {"actionid": stock[0]["actionid"], "operations": ops})
        print("stock admin action: pinned to Email")
    else:
        print("stock admin action: already Email only")

# Monitoring: the adapter's readiness endpoint (ListenHealthPort 10055, set by setup-adapter.sh).
# 1 when enrolled, connected to the relay and able to reach the API; 0 otherwise.
zs = api("host.get", {"filter": {"host": [args.server_host]}, "output": ["hostid"]})[0]["hostid"]
key = "bridge.adapter.ready"
# Adapter down = connection refused = item not supported; the first step turns that into 0.
PREPROC = [
    {"type": 26, "params": "-1", "error_handler": 2, "error_handler_params": "0"},
    {"type": 21, "error_handler": 0, "error_handler_params": "",
     "params": "try { return JSON.parse(value).ready === true ? 1 : 0; } catch (e) { return 0; }"},
]
it = api("item.get", {"hostids": zs, "filter": {"key_": key}, "output": ["itemid"]})
if it:
    api("item.update", {"itemid": it[0]["itemid"], "preprocessing": PREPROC})
    print("item Service: Zabbix bridge adapter: preprocessing refreshed")
else:
    api("item.create", {
        "hostid": zs, "name": "Service: Zabbix bridge adapter", "key_": key, "type": 19,
        "value_type": 3, "delay": "1m", "url": "http://127.0.0.1:10055/ready", "timeout": "5s",
        "status_codes": "", "preprocessing": PREPROC,
        "tags": [{"tag": "component", "value": "mobile"}],
        "description": "Zabbix mobile app bridge adapter (setup-adapter.sh): /ready is true when it is "
                       "enrolled with Zabbix Bridge, its stream is open and the local API answers."})
    print("item Service: Zabbix bridge adapter: created")
desc = "Zabbix bridge adapter is not ready (no mobile app or push)"
if api("trigger.get", {"hostids": zs, "filter": {"description": desc}, "output": ["triggerid"]}):
    print("trigger: exists")
else:
    api("trigger.create", {"description": desc, "priority": 3,
                           "expression": f"max(/{args.server_host}/{key},5m)=0 or nodata(/{args.server_host}/{key},5m)=1"})
    print("trigger: created")
