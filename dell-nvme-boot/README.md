# Boot Proxmox from a PCIe NVMe card on a Dell R730xd

Moving a Proxmox VE boot pool (ZFS `rpool`) off SAS/SATA drives onto a PCIe NVMe add-in card in a Dell PowerEdge 13th-generation server, live, with a boot test you can undo.

**Result:** an R730xd on BIOS 2.19.0 booted straight from a **Dell Express Flash NVMe PM1725 1.6TB AIC**, with no Clover or USB stick. Reports online say R730s won't boot from PCIe NVMe. Those were generic M.2 adapter cards, which have no UEFI driver the BIOS can use. Dell's own Express Flash cards carry their own. Other cards and BIOS versions: *not tested*.

Why bother: the R730xd's rear flex bays run hot, so boot drives there set the fan speed for the whole server. Moving the boot pool to a PCIe slot lets those bays go empty.

> **Warning.** This erases the NVMe card, and the last step changes how the server boots. Have a current backup. Keep the old boot drives first in the boot order until the card has booted several times.

## Before you start

- **UEFI boot mode.** Don't switch to BIOS (legacy) mode: a Proxmox UEFI install won't start.
- BIOS → Integrated Devices: **Memory Mapped I/O above 4 GB** Enabled; Slot Disablement: the card's slot **Enabled** ("Boot Driver Disabled" stops the card's UEFI driver); Slot Bifurcation: Default for a single-drive card.
- Secure Boot off (Proxmox's default install).
- Use an x8 slot wired to a CPU that's installed. A one-CPU R730xd can't use the slots on CPU 2.
- Something that reads NVMe temperatures, if you control the fans yourself (see [dell-fan-guard](../dell-fan-guard/)).

## 1. Fit the card and check its health

Shut down, unplug, fit the card, and start normally from the existing drives.

```sh
nvme list
nvme smart-log /dev/nvme0     # critical_warning 0, percentage_used, media_errors, available_spare
lspci -vv -s <bus:dev.fn> | grep -E 'LnkCap|LnkSta'   # PM1725: 8GT/s x8
```

## 2. Look at what's on a used card

Used enterprise drives are often sold unwiped. Read without writing:

```sh
sgdisk -p /dev/nvme0n1
sgdisk -i 2 /dev/nvme0n1 | grep 'GUID code'
```

The card tested here had partition types `381CFCCC-7288-11E0-92EE-000C2911D0B2` and `77719A0C-A4A0-11E3-A47E-000C29745A24`: **VMware vSAN**. Sampling a few offsets showed compressible, unencrypted data, which means the previous owner's VM data:

```sh
for off in 1024 100000 500000; do
  dd if=/dev/nvme0n1p2 bs=1M skip=$off count=1 iflag=direct 2>/dev/null | gzip -c | wc -c
done   # ~1 KB = empty; close to 1 MB = random or encrypted; anything between = readable data
```

Don't go poking through it. Erase it.

## 3. Erase and partition

```sh
nvme id-ctrl /dev/nvme0 -H | grep -i 'crypto erase'   # "Crypto Erase Supported as part of Secure Erase"
nvme id-ns /dev/nvme0n1 -H | grep 'LBA Format'

# --ses=2 is a crypto erase (--ses=1 a user-data erase). Keep the 512-byte format (lbaf 0):
# an older BIOS is likelier to boot from it, and ZFS still writes 4K blocks (ashift=12).
nvme format /dev/nvme0n1 --ses=2 --lbaf=0 --force
blockdev --rereadpt /dev/nvme0n1    # the kernel keeps the old partitions in memory otherwise

# Proxmox installer layout: BIOS boot, 1 GB ESP, ZFS on the rest
sgdisk -Z /dev/nvme0n1
sgdisk -a1 -n1:34:2047 -t1:EF02 /dev/nvme0n1    # -a1 or sgdisk refuses sector 34
sgdisk -n2:2048:+1G -t2:EF00 -n3:0:0 -t3:BF01 /dev/nvme0n1
blockdev --rereadpt /dev/nvme0n1; udevadm settle
```

Check the old data is gone by rerunning the sampling loop on `/dev/nvme0n1`: every sample is empty.

## 4. Boot partition and mirror, live

```sh
ID=/dev/disk/by-id/nvme-<model>_<serial>      # ls /dev/disk/by-id/ | grep nvme
proxmox-boot-tool format ${ID}-part2
udevadm trigger --name-match=nvme0n1p2; udevadm settle   # else init fails: "has wrong filesystem (!= vfat)"
proxmox-boot-tool init ${ID}-part2
proxmox-boot-tool refresh          # copies kernels and the kernel pin, if any, to every ESP
proxmox-boot-tool status           # the new ESP is listed with the same kernels

zpool status rpool                 # note an existing member's name
zpool attach rpool <existing-member>-part3 ${ID}-part3
zpool status rpool                 # wait for the resilver (150 GB took about 2 minutes)
```

The new partition can be larger than the old drives. A mirror uses the smallest member's size until the small ones are gone.

**`proxmox-boot-tool init` puts the new disk first in the UEFI boot order.** Put the old drives back in front for now:

```sh
efibootmgr                         # find the new "Linux Boot Manager" entry (its HD(2,GPT,<partuuid>) matches the card)
efibootmgr -o <old1>,<old2>,<new>,<rest>
```

## 5. Boot test, without a console

`BootNext` boots one entry once; the firmware clears it afterwards, so a failure falls back to the old drives.

```sh
efibootmgr -n <new>
systemctl reboot
# after it's back
efibootmgr | grep BootCurrent      # == <new>: booted from the card
bootctl status | grep Partition    # the card's ESP partuuid
```

Repeat once from a full power-off. If the entry is missing, greyed out or skipped, the old drives boot as before. In that case keep the ESP on one old drive (or an internal USB/SD device) and leave only the pool on NVMe: the BIOS loads the bootloader from the drive, then Linux finds the pool on the NVMe card.

## 6. Retire the old boot drives

After several good boots:

```sh
efibootmgr -o <new>,<old1>,<old2>,<rest>
zpool detach rpool <old1>-part3
zpool detach rpool <old2>-part3
proxmox-boot-tool clean            # forgets ESPs that are gone
efibootmgr -b <old1> -B; efibootmgr -b <old2> -B
zpool online -e rpool ${ID}-part3  # grow to the card's size
```

Then shut down and pull the old drives.

A safer order, used in the tested run: put the card first in the boot order, shut down, pull the old drives **while they're still in the pool**, and power on. That boot is your cold-boot test. If it fails, put the drives back and nothing is lost. If it boots, `zpool status` shows them UNAVAIL; detach them by the GUIDs it lists, then run the cleanup above.

**The iDRAC reports critical afterwards.** "Drive N is removed from disk drive bay 1" in the event log holds the iDRAC8's overall health at critical, which SNMP monitoring will alert on. Save the log, then clear it (Server → Logs), and health returns to OK.

**With one card, `rpool` has no redundancy.** Add a second card the same way (partition, `proxmox-boot-tool init`, `zpool attach rpool ${ID}-part3 <second>-part3`) before you detach the last old drive, or accept a single boot drive backed up elsewhere.

## Backing out

```sh
efibootmgr -b <new> -B
zpool detach rpool ${ID}-part3
wipefs -a ${ID}-part2; proxmox-boot-tool clean
```

Then shut down and remove the card.

## Tested

One Dell R730xd (BIOS 2.19.0, iDRAC8 2.86.86.86, UEFI, Secure Boot off) on Proxmox VE 9 with a ZFS mirror `rpool` on two SAS SSDs in the rear flex bays, and one Dell PM1725 1.6 TB AIC (firmware KPYA8D3Q) in an x8 slot. The boot test passed from a warm reboot and from a full power-off with the old drives removed, and the old drives were then detached (pool grown to 1.45 TB). *A second card is not tested yet.*
