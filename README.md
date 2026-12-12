# infrastructure-ops

Stuff to make life easier along the way: small, standalone tools from running a homelab.

| Tool | What it does |
|---|---|
| [dell-fan-guard](dell-fan-guard/) | Quieter Dell PowerEdge fans, driven by every temperature including each drive's own SMART limit, and never louder than stock |
| [dell-nvme-boot](dell-nvme-boot/) | Move a Proxmox ZFS boot pool onto a PCIe NVMe card in a Dell R730xd, live, with a boot test you can undo |
| [zabbix/](zabbix/) | Zabbix tools and notes, listed below |

## Zabbix

| Tool | What it does |
|---|---|
| [apt-updates](zabbix/apt-updates/) | Template for pending and security APT updates on Debian, Ubuntu and Proxmox, with nothing installed on the hosts |
| [nginx-cert-discovery](zabbix/nginx-cert-discovery/) | Discovers every TLS site nginx serves and watches each certificate's expiry and validity |
| [alert-hygiene](zabbix/alert-hygiene/) | Notes and a script for fewer, truer alerts |
| [telegram-relay](zabbix/telegram-relay/) | Sends alerts to Telegram with a per-minute cap and a digest for the overflow |
| [mobile-push](zabbix/mobile-push/) | Official Zabbix mobile app with rate-limited push and a health check for its bridge adapter |

MIT licensed; see [LICENSE](LICENSE).
