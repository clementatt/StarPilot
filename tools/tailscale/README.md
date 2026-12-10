# Tailscale on the comma device

Reach the device (SSH, and the StarPilot web page on port 8082) from anywhere
over your own Tailscale network. No openpilot code is changed.

## Install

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

Running the script again is safe: it updates Tailscale and refreshes the boot line.

## Options

| Variable      | Default                  | Meaning                                    |
|---------------|--------------------------|--------------------------------------------|
| `TS_AUTHKEY`  | (none)                   | Log in with an auth key                    |
| `TS_HOSTNAME` | `comma-<dongle id>`      | Name shown on your tailnet                 |
| `TS_VERSION`  | latest stable            | Pin a Tailscale version, e.g. `1.76.1`     |
| `TS_TUN`      | `userspace`              | `kernel` uses `/dev/net/tun` via sudo      |

## Status and uninstall

```bash
/data/tailscale/tailscale --socket=/data/tailscale/tailscaled.sock status
curl -fsSL https://raw.githubusercontent.com/clementatt/StarPilot/zh-chs-selfuse-stable/tools/tailscale/install.sh | bash -s -- --uninstall
```

Uninstall stops Tailscale and removes the boot line; `rm -rf /data/tailscale` also deletes the files and login.

## Notes

- Reinstalling openpilot from the setup screen rewrites `/data/continue.sh`; run the script again afterwards.
- With userspace networking, connections *to* the device over Tailscale work (SSH, 8082).
  The device's own processes do not route traffic *out* through the tailnet.
