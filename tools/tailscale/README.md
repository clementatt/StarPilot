# Tailscale on the comma device

Reach the device (SSH, and the StarPilot web page on port 8082) from anywhere
over your own Tailscale network. No openpilot code is changed.

## Automatic install (no SSH)

On the `zh-chs-selfuse-stable` branch, `launch_openpilot.sh` runs
`tools/tailscale/install.sh --boot` in the background at every boot. It never
blocks or stops openpilot. It:

1. downloads Tailscale into `/data/tailscale/` if it isn't there (retrying while the network comes up),
2. starts it and adds the boot line to `/data/continue.sh` (see below),
3. until the device is logged in, prints a login URL to the launcher console every 30 seconds:

```
[tailscale] Tailscale needs login. Open this URL and approve the device:
[tailscale]   https://login.tailscale.com/a/...
```

So after updating to this branch through Galaxy (Software page) and rebooting, open
Galaxy's live console, open that URL and approve the device. When it is done the console shows
`[tailscale] Connected. Tailnet address: 100.x.y.z`.

To log in without a URL, put an auth key in `/data/tailscale/authkey` (needs SSH once).
To turn the automatic install off: `touch /data/tailscale/disabled` (or use `--uninstall`).
Install details go to `/data/tailscale/boot.log`.

## Manual install (SSH)

SSH into the device, then run:

```bash
curl -fsSL https://raw.githubusercontent.com/clementatt/StarPilot/zh-chs-selfuse-stable/tools/tailscale/install.sh | bash
```

The script prints a login URL. Open it in a browser and approve the device.
To log in without a browser, create an auth key in the Tailscale admin console
and pass it:

```bash
curl -fsSL https://raw.githubusercontent.com/clementatt/StarPilot/zh-chs-selfuse-stable/tools/tailscale/install.sh | TS_AUTHKEY=tskey-auth-... bash
```

If the device already runs this branch, `bash /data/openpilot/tools/tailscale/install.sh` does the same.

Afterwards: `ssh comma@<tailnet IP>` or open `http://<tailnet IP>:8082`.

## What it does

- Downloads the official static `tailscale` and `tailscaled` (arm64) into `/data/tailscale/`.
- Writes `/data/tailscale/start.sh`, which starts `tailscaled` in the background
  (userspace networking by default, so no kernel TUN support or root is needed).
- Adds one line, marked `# tailscale-autostart`, to `/data/continue.sh` just before
  openpilot is launched, so Tailscale starts at every boot. A backup of the original
  is kept at `/data/tailscale/continue.sh.bak`. If the start fails, openpilot still boots.
- Login state is kept in `/data/tailscale/state/`, so it survives reboots and updates.

Running the script again is safe: it keeps the installed Tailscale version (no download;
`TS_UPGRADE=1` upgrades to the latest release) and refreshes the boot line. Only one run
goes at a time: a second run started meanwhile stops with a message instead of fighting the first.

## Options

| Variable      | Default                  | Meaning                                    |
|---------------|--------------------------|--------------------------------------------|
| `TS_AUTHKEY`  | (none)                   | Log in with an auth key                    |
| `TS_HOSTNAME` | `comma-<dongle id>`      | Name shown on your tailnet                 |
| `TS_VERSION`  | installed version (latest stable on a first install) | Pin a Tailscale version, e.g. `1.76.1` |
| `TS_UPGRADE`  | (none)                   | `1` downloads the latest stable release (about 37 MB) |
| `TS_TUN`      | `userspace`              | `kernel` uses `/dev/net/tun` via sudo; the choice is saved |

## Status and uninstall

```bash
/data/tailscale/tailscale --socket=/data/tailscale/tailscaled.sock status
curl -fsSL https://raw.githubusercontent.com/clementatt/StarPilot/zh-chs-selfuse-stable/tools/tailscale/install.sh | bash -s -- --uninstall
```

Uninstall stops Tailscale, removes the boot line and turns off the automatic install; `rm -rf /data/tailscale` also deletes the files and login.

## Opening Galaxy at the tailnet address

In the default userspace mode, connections from the tailnet reach Galaxy from
`127.0.0.1`, so `http://<tailnet IP>:8082` answers `{"error": "Local access only"}`
(Galaxy's host check). Either:

- switch to kernel mode, if `/dev/net/tun` exists (it does on comma 4 / AGNOS 4.9 kernels).
  Run it with `nohup`, because your SSH session over Tailscale drops while tailscaled restarts:

  ```bash
  curl -fsSL https://raw.githubusercontent.com/clementatt/StarPilot/zh-chs-selfuse-stable/tools/tailscale/install.sh -o /tmp/ts.sh
  TS_TUN=kernel nohup bash /tmp/ts.sh > /data/tailscale/switch.log 2>&1 &
  ```

  On this branch the device already has the script, so this works too:
  `TS_TUN=kernel nohup bash /data/openpilot/tools/tailscale/install.sh > /data/tailscale/switch.log 2>&1 &`.
  Start it once and let it finish (`pgrep -af install.sh` shows a run still going).

  Reconnect after about 30 seconds. The login and tailnet IP stay the same. Galaxy then opens at
  `http://<tailnet IP>:8082` and asks for the Galaxy password. If kernel mode does not come up, the
  script falls back to userspace mode by itself and copies the last lines of
  `/data/tailscale/tailscaled.log` into `/data/tailscale/switch.log`, which show why.
- or use an SSH tunnel: `ssh -L 8082:127.0.0.1:8082 comma@<tailnet IP>`, then open `http://localhost:8082`.

## Notes

- Reinstalling openpilot from the setup screen rewrites `/data/continue.sh`; run the script again afterwards.
- With userspace networking, connections *to* the device over Tailscale work (SSH, 8082).
  The device's own processes do not route traffic *out* through the tailnet.
