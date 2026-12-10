#!/usr/bin/env bash
# One-step Tailscale install for a comma device running AGNOS (StarPilot/openpilot).
#
# Everything lives in /data/tailscale and survives reboots and openpilot updates.
#
# Usage (on the device, over SSH):
#   bash install.sh                   install, start, log in (prints a login URL)
#   TS_AUTHKEY=tskey-... bash install.sh   log in with an auth key, no browser needed
#   bash install.sh --uninstall       stop Tailscale, remove the boot hook, turn off auto-install
#   bash install.sh --boot            used by launch_openpilot.sh at every boot (see below)
#
# --boot runs in the background at every boot without SSH: it installs Tailscale if
# needed, starts it, and until the device is logged in prints a login URL to the
# launcher console every 30 s (visible in Galaxy's live console). It never blocks or
# breaks openpilot. Create /data/tailscale/disabled to turn it off. An auth key can be
# put in /data/tailscale/authkey to log in without a URL.
#
# Optional environment variables:
#   TS_VERSION   Tailscale version to install (default: latest stable)
#   TS_HOSTNAME  name on your tailnet (default: comma-<dongle id> or comma)
#   TS_AUTHKEY   auth key from the Tailscale admin console
#   TS_TUN       "userspace" (default, needs no kernel TUN support) or "kernel".
#                The choice is saved in /data/tailscale/tun_mode and kept at every boot.
#                Use kernel when /dev/net/tun exists: then http://<tailnet IP>:8082 reaches
#                Galaxy directly (userspace mode hands connections over from 127.0.0.1,
#                which Galaxy's host check rejects with "Local access only").
#                Switch an installed device with:  TS_TUN=kernel bash install.sh
set -euo pipefail

TS_DIR=/data/tailscale
CONTINUE=/data/continue.sh
MARKER="# tailscale-autostart"
HOOK_LINE="[ -x $TS_DIR/start.sh ] && $TS_DIR/start.sh || true $MARKER"
SOCK="$TS_DIR/tailscaled.sock"
if [ -z "${TS_TUN:-}" ] && [ -s "$TS_DIR/tun_mode" ]; then
  TS_TUN="$(tr -d '[:space:]' < "$TS_DIR/tun_mode")"
fi
TS_TUN="${TS_TUN:-userspace}"
RAW_URL="https://raw.githubusercontent.com/clementatt/StarPilot/zh-chs-selfuse-stable/tools/tailscale/install.sh"
MODE="${1:-install}"
if [ "$TS_TUN" = "kernel" ]; then
  TS=(sudo -n "$TS_DIR/tailscale" --socket="$SOCK")   # kernel mode: tailscaled runs as root
else
  TS=("$TS_DIR/tailscale" --socket="$SOCK")
fi

log() { echo "[tailscale] $*"; }
die() { echo "[tailscale] ERROR: $*" >&2; exit 1; }

remove_hook() {
  [ -f "$CONTINUE" ] && grep -qF "$MARKER" "$CONTINUE" || return 0
  local tmp
  tmp="$(mktemp)"
  grep -vF "$MARKER" "$CONTINUE" > "$tmp" || true
  cat "$tmp" > "$CONTINUE"   # keep the file's owner and mode
  rm -f "$tmp"
  log "Removed boot hook from $CONTINUE"
}

stop_daemon() {
  pkill -f "$TS_DIR/tailscaled" 2>/dev/null || true
  sudo -n pkill -f "$TS_DIR/tailscaled" 2>/dev/null || true   # kernel mode runs it as root
  for _ in $(seq 1 10); do
    pgrep -f "$TS_DIR/tailscaled" >/dev/null || return 0
    sleep 0.5
  done
}

# --- uninstall ----------------------------------------------------------------
if [ "$MODE" = "--uninstall" ]; then
  [ -x "$TS_DIR/tailscale" ] && "${TS[@]}" down 2>/dev/null || true
  stop_daemon
  remove_hook
  mkdir -p "$TS_DIR" && touch "$TS_DIR/disabled"
  log "Tailscale stopped and auto-install turned off ($TS_DIR/disabled)."
  log "Files are kept in $TS_DIR (rm -rf $TS_DIR deletes them and the login; then boot auto-install comes back)."
  exit 0
fi
case "$MODE" in install|--boot) ;; *) die "Unknown option: $MODE";; esac

# --- boot mode: quiet, never fails, runs in the background --------------------
if [ "$MODE" = "--boot" ]; then
  [ -f /AGNOS ] && [ -d /data ] || exit 0
  [ -f "$TS_DIR/disabled" ] && exit 0
  mkdir -p "$TS_DIR"
  exec 9>"$TS_DIR/.boot.lock"
  flock -n 9 || exit 0       # already running
  BOOT_LOG="$TS_DIR/boot.log"
  [ -f "$BOOT_LOG" ] && [ "$(stat -c %s "$BOOT_LOG")" -gt 1000000 ] && mv -f "$BOOT_LOG" "$BOOT_LOG.old"
  # Install (retrying while the network comes up), quietly; output goes to boot.log.
  for attempt in $(seq 1 30); do
    if TS_BOOT=1 "$0" install >>"$BOOT_LOG" 2>&1 </dev/null 9>&-; then
      break
    fi
    [ "$attempt" = 30 ] && { log "Install failed; see $BOOT_LOG. Will retry at next boot."; exit 0; }
    sleep 20
  done
  # Until logged in, show the login URL in the launcher console.
  for _ in $(seq 1 120); do
    state="$("${TS[@]}" status --json 2>/dev/null | python3 -c 'import json,sys
try:
  d = json.load(sys.stdin)
except Exception:
  d = {}
ips = [ip for ip in (d.get("TailscaleIPs") or []) if "." in ip]
print(d.get("BackendState", ""), d.get("AuthURL", "") or "-", ips[0] if ips else "-")' 2>/dev/null || true)"
    read -r backend url ip <<<"${state:-x - -}"
    if [ "$backend" = "Running" ]; then
      log "Connected. Tailnet address: $ip  (ssh comma@$ip, http://$ip:8082)"
      exit 0
    fi
    if [ "$url" != "-" ]; then
      log "=================================================================="
      log "Tailscale needs login. Open this URL and approve the device:"
      log "  $url"
      log "=================================================================="
    fi
    sleep 30
  done
  log "Still not logged in; will show the login URL again at next boot."
  exit 0
fi

# --- checks -------------------------------------------------------------------
[ -f /AGNOS ] || die "/AGNOS not found: run this on the comma device itself."
[ -d /data ] && [ -w /data ] || die "/data is not writable."
[ "$(uname -m)" = "aarch64" ] || die "Expected an aarch64 device, got $(uname -m)."
[ -f "$CONTINUE" ] || die "$CONTINUE not found; is openpilot installed?"
case "$TS_TUN" in userspace|kernel) ;; *) die "TS_TUN must be userspace or kernel";; esac
if [ "$TS_TUN" = "kernel" ] && [ ! -c /dev/net/tun ]; then
  die "/dev/net/tun is missing on this kernel; use TS_TUN=userspace."
fi
# A manual install turns boot auto-install back on.
rm -f "$TS_DIR/disabled"

# --- download -----------------------------------------------------------------
mkdir -p "$TS_DIR/state"
if [ -z "${TS_VERSION:-}" ] && [ -x "$TS_DIR/tailscaled" ] && [ -n "${TS_BOOT:-}" ]; then
  TS_VERSION="$("$TS_DIR/tailscaled" --version 2>/dev/null | head -n1)"   # at boot, don't upgrade
fi
if [ -z "${TS_VERSION:-}" ]; then
  TS_VERSION="$(curl -fsSL --max-time 30 'https://pkgs.tailscale.com/stable/?mode=json' \
    | python3 -c 'import json,sys; print(json.load(sys.stdin)["TarballsVersion"])')" \
    || die "Could not look up the latest Tailscale version; set TS_VERSION=1.xx.x and retry."
fi
if [ -x "$TS_DIR/tailscaled" ] && "$TS_DIR/tailscaled" --version 2>/dev/null | head -n1 | grep -qxF "$TS_VERSION"; then
  log "Tailscale $TS_VERSION already installed."
else
  log "Downloading Tailscale $TS_VERSION (arm64)..."
  tmp="$(mktemp -d)"
  trap 'rm -rf "$tmp"' EXIT
  curl -fSL --retry 3 --max-time 300 -o "$tmp/ts.tgz" "https://pkgs.tailscale.com/stable/tailscale_${TS_VERSION}_arm64.tgz" \
    || die "Download failed."
  tar -xzf "$tmp/ts.tgz" -C "$tmp"
  stop_daemon
  install -m 0755 "$tmp/tailscale_${TS_VERSION}_arm64/tailscale"  "$TS_DIR/tailscale"
  install -m 0755 "$tmp/tailscale_${TS_VERSION}_arm64/tailscaled" "$TS_DIR/tailscaled"
  log "Installed to $TS_DIR"
fi

# --- start script (run at every boot from continue.sh) ------------------------
write_start_script() {
  local daemon_cmd old
  if [ "$TS_TUN" = "kernel" ]; then
    daemon_cmd="sudo -n $TS_DIR/tailscaled --state=$TS_DIR/state/tailscaled.state --socket=$SOCK"
    TS=(sudo -n "$TS_DIR/tailscale" --socket="$SOCK")
  else
    # Files left by a root (kernel-mode) daemon must stay writable for the comma user.
    sudo -n chown -R "$(id -u):$(id -g)" "$TS_DIR/state" 2>/dev/null || true
    daemon_cmd="$TS_DIR/tailscaled --tun=userspace-networking --state=$TS_DIR/state/tailscaled.state --socket=$SOCK"
    TS=("$TS_DIR/tailscale" --socket="$SOCK")
  fi
  echo "$TS_TUN" > "$TS_DIR/tun_mode"
  old="$(cat "$TS_DIR/start.sh" 2>/dev/null || true)"
  cat > "$TS_DIR/start.sh" <<START
#!/usr/bin/env bash
# Generated by tools/tailscale/install.sh. Starts tailscaled in the background.
LOG=$TS_DIR/tailscaled.log
[ -f $TS_DIR/disabled ] && exit 0
pgrep -f "$TS_DIR/tailscaled" >/dev/null && exit 0
# keep the log small
[ -f "\$LOG" ] && [ "\$(stat -c %s "\$LOG")" -gt 5000000 ] && mv -f "\$LOG" "\$LOG.old"
nohup $daemon_cmd >>"\$LOG" 2>&1 </dev/null &
exit 0
START
  chmod 0755 "$TS_DIR/start.sh"
  if [ "$old" != "$(cat "$TS_DIR/start.sh")" ]; then
    stop_daemon   # mode or flags changed: restart tailscaled with the new start script
    rm -f "$SOCK"
    log "tailscaled mode: $TS_TUN"
  fi
}

# Start tailscaled and wait until its local API answers (any backend state).
start_and_wait() {
  local state=""
  "$TS_DIR/start.sh"
  for _ in $(seq 1 60); do
    state="$("${TS[@]}" status --json 2>/dev/null | python3 -c 'import json,sys
try:
  print(json.load(sys.stdin).get("BackendState", ""))
except Exception:
  print("")' 2>/dev/null || true)"
    case "$state" in ""|NoState) sleep 0.5;; *) return 0;; esac
  done
  return 1
}

write_start_script

# --- boot hook in continue.sh (keeps Tailscale running even on other branches) -
if grep -qF "$MARKER" "$CONTINUE"; then
  remove_hook   # refresh the line in case it changed between versions of this script
fi
tmp_c="$(mktemp)"
if grep -qE '^[[:space:]]*exec[[:space:]]' "$CONTINUE"; then
  # put the hook just before the first exec, so it runs before openpilot takes over
  awk -v hook="$HOOK_LINE" '!done && /^[[:space:]]*exec[[:space:]]/ {print hook; done=1} {print}' "$CONTINUE" > "$tmp_c"
else
  # no exec: put it right after the shebang
  awk -v hook="$HOOK_LINE" 'NR==1 {print; print hook; next} {print}' "$CONTINUE" > "$tmp_c"
fi
[ -f "$TS_DIR/continue.sh.bak" ] || cp -p "$CONTINUE" "$TS_DIR/continue.sh.bak"
cat "$tmp_c" > "$CONTINUE"
rm -f "$tmp_c"
log "Boot hook is in $CONTINUE (original saved as $TS_DIR/continue.sh.bak)"

# --- start now and log in -----------------------------------------------------
if ! start_and_wait; then
  if [ "$TS_TUN" = "kernel" ]; then
    log "Kernel mode did not come up; falling back to userspace networking (see $TS_DIR/tailscaled.log)."
    TS_TUN=userspace
    write_start_script
    start_and_wait || die "tailscaled did not start; see $TS_DIR/tailscaled.log"
  else
    die "tailscaled did not start; see $TS_DIR/tailscaled.log"
  fi
fi

if [ -z "${TS_HOSTNAME:-}" ]; then
  dongle="$(cat /data/params/d/DongleId 2>/dev/null || true)"
  TS_HOSTNAME="comma${dongle:+-$dongle}"
fi
if [ -z "${TS_AUTHKEY:-}" ] && [ -s "$TS_DIR/authkey" ]; then
  TS_AUTHKEY="$(tr -d '[:space:]' < "$TS_DIR/authkey")"
fi
UP_ARGS=(--hostname="$TS_HOSTNAME" --accept-dns=false)
[ -n "${TS_AUTHKEY:-}" ] && UP_ARGS+=(--authkey="$TS_AUTHKEY")

if "${TS[@]}" status >/dev/null 2>&1; then
  log "Already logged in."
elif [ -n "${TS_BOOT:-}" ] && [ -z "${TS_AUTHKEY:-}" ]; then
  # At boot, start the login in the background; --boot prints the URL to the console.
  nohup "${TS[@]}" up "${UP_ARGS[@]}" >>"$TS_DIR/boot.log" 2>&1 </dev/null &
  log "Waiting for login."
  exit 0
else
  log "Logging in. If a URL is printed, open it in a browser and approve this device."
  "${TS[@]}" up "${UP_ARGS[@]}"
fi

ip4="$("${TS[@]}" ip -4 2>/dev/null || true)"
log "Done. Tailscale starts automatically at every boot."
[ -n "$ip4" ] && log "Tailnet address: $ip4  (e.g. ssh comma@$ip4, http://$ip4:8082)"
log "Status:    ${TS[*]} status"
log "Uninstall: curl -fsSL $RAW_URL | bash -s -- --uninstall"
