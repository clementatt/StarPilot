#!/usr/bin/env bash

# Self-use: install/start Tailscale in the background (never blocks or stops openpilot).
# Turn off with: touch /data/tailscale/disabled
if [ -f /AGNOS ] && [ -x ./tools/tailscale/install.sh ]; then
  ./tools/tailscale/install.sh --boot &
fi

exec ./launch_chffrplus.sh
