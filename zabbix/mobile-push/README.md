# Zabbix mobile app with rate-limited push

Get Zabbix problems as **push notifications** on your phone, and acknowledge them from the official Zabbix app, **without exposing the frontend or API** to the internet or a VPN. Pushes are rate-limited so a bad night can't bury you, and the bridge adapter that makes it work is monitored itself.

## How the app connects

The official app (iOS and Android, released with Zabbix 8.0) never talks to your server. A small service, the **bridge adapter** (package `zabbix-bridge-adapter`), runs next to the server, enrolls it with **Zabbix's hosted relay** over an outbound connection, and relays the app's requests to your local API. The Zabbix server sends pushes through the adapter.

Things to know before you start:
- Problem and alert data pass through Zabbix's relay.
- The adapter won't start until you accept the **Zabbix Mobile Application EULA** (`zabbix_bridge_adapter license show`).
- Zabbix caps push at **500 notifications a day** per adapter.

## What the scripts set up

`setup-adapter.sh` (as root on the Zabbix server):
- installs `zabbix-bridge-adapter` and points it at the local API;
- listens on **127.0.0.1 only** (port 10054 for the server, 10055 for health);
- keeps the package's minimal `AllowedAPIMethods` list: read problems, events, triggers, hosts and groups; acknowledge events; register and remove devices;
- records your EULA acceptance, starts the adapter, sets `BridgeAdapterURL` for the server and restarts it.

`push-setup.py` (anywhere with API access):

| Object | Setting |
|---|---|
| Media type `Push notification` | Enabled, **one session at a time** |
| The app user's media | Push to `*` (all their devices), **Average and above** by default |
| Action `Push: problems` | Average and above; **one message per problem** plus one on recovery, no repeats; nothing for problems suppressed by maintenance |
| Stock action `Report problems to Zabbix administrators` | Problem step pinned to **Email**. It sends through *all* of a user's media, so otherwise every push arrives twice |
| Item `Service: Zabbix bridge adapter` | HTTP agent on the adapter's `/ready`, every minute; 1 ready, 0 not. A stopped adapter reads 0 at once ("check for not supported value" → 0) |
| Trigger `Zabbix bridge adapter is not ready (no mobile app or push)` | Average, when it's 0 or silent for 5 minutes |

## Install

1. Read the EULA and note its version:
   ```sh
   apt-get install zabbix-bridge-adapter
   zabbix_bridge_adapter license show | less
   ```
2. Create an API token (Users → API tokens) for a Super admin, save it to a file (mode 600), then run, as root on the server:
   ```sh
   ACCEPT_EULA=<version> ZABBIX_TOKEN_FILE=/root/.zabbix-token bash setup-adapter.sh
   ```
   It ends with `adapter ready` once the adapter has enrolled and opened its stream to the relay.
3. Set up push and the health check:
   ```sh
   ZABBIX_TOKEN_FILE=/root/.zabbix-token python3 push-setup.py --user Admin
   ```
   `--min-severity 4` pushes High and Disaster only.
4. Install the Zabbix app, sign in, and add the phone as a device in the Zabbix web interface. Remove it there if the phone is lost.
5. Test: create a throwaway host with a trapper item and an Average trigger, send `1` with `zabbix_sender`, then `0`. Check Reports → Action log: one push for the problem and one for the recovery.

## Notes

- If the adapter logs "EULA acceptance is required" right after you accepted, the acceptance record was written by root and the service user can't read it. The script accepts as the service user and fixes ownership for that reason.
- A package upgrade that ships a newer EULA needs a new `ACCEPT_EULA`.
- Built and run on Zabbix 8.0.0 (server, frontend and adapter on one Debian 13 machine) with the iOS app.
