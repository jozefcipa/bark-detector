# bark-detector: control surface. Everything runs on your laptop; Pi recipes go over SSH.
#
#   just dev           dashboard + fake API at http://localhost:5173
#   just provision     configure a fresh Pi with Ansible
#   just deploy        build the dashboard and ship the app to the Pi
#   just logs          follow the detector's logs on the Pi
#
# The Pi's address defaults to its Tailscale MagicDNS name; override with
# BARK_PI=bark-detector.local just logs (or any SSH host alias).

pi := env('BARK_PI', 'bark-detector')

# List available recipes.
default:
    @just --list

# --- dashboard (local) -------------------------------------------------------

# Install dashboard dependencies.
install:
    cd dashboard && npm ci

# Dashboard against the fake API: mock on :8090, UI on :5173. Ctrl+C stops both.
dev:
    #!/usr/bin/env bash
    set -euo pipefail
    cd dashboard
    trap 'kill 0' EXIT
    node --watch mock/server.ts &
    npx vite

# Dashboard against the real detector on the Pi.
dev-pi:
    cd dashboard && API_URL=http://{{pi}}:8080 npx vite

# Run all tests (dashboard now, detector once it exists).
test:
    #!/usr/bin/env bash
    set -euo pipefail
    (cd dashboard && npm test)
    if [ -d detector/tests ]; then
      (cd detector && python3 -m unittest discover tests)
    fi

# Type-check and build the dashboard into dashboard/dist.
build:
    cd dashboard && npm run build

# --- provision + deploy (Ansible, from this machine) ------------------------

# Configure the Pi from scratch. Extra args pass through, e.g. `just provision --check`.
provision *args: _ansible
    cd ansible && ansible-playbook site.yml {{args}}

# Ship app code, model and the built dashboard, then restart the service.
deploy: build _ansible
    cd ansible && ansible-playbook site.yml --tags app

_ansible:
    #!/usr/bin/env bash
    if ! command -v ansible-playbook >/dev/null 2>&1; then
      echo "✗ ansible-playbook not found, install it first: brew install ansible" >&2
      exit 1
    fi

# --- the Pi (over SSH) -------------------------------------------------------

# Open a shell on the Pi.
ssh:
    ssh {{pi}}

# Service state.
status:
    ssh {{pi}} systemctl status bark-detector --no-pager

# Follow the detector's logs.
logs:
    ssh -t {{pi}} journalctl -u bark-detector -f -n 100

# Restart the detector.
restart:
    ssh {{pi}} sudo systemctl restart bark-detector

# Works while the detector runs because bark_mic is a shared (dsnoop) ALSA device.
# Record SECONDS of audio on the Pi into ./recordings, to check mic levels or collect test clips.
record seconds="10":
    #!/usr/bin/env bash
    set -euo pipefail
    mkdir -p recordings
    f="recordings/$(date +%Y%m%d-%H%M%S).wav"
    ssh {{pi}} "arecord -D bark_mic -f S16_LE -r 16000 -c 1 -d {{seconds}} -q -t wav -" > "$f"
    echo "✓ saved $f"

# Adjust mic capture gain interactively (persist with: just mixer-save).
mixer:
    ssh -t {{pi}} alsamixer

# Persist the current mixer levels across reboots.
mixer-save:
    ssh {{pi}} sudo alsactl store

# Copy the barks database here (./data/barks.db) for backup or inspection.
db-pull:
    mkdir -p data
    scp {{pi}}:/var/lib/bark-detector/barks.db data/barks.db

# --- tailscale (one-time, interactive) ---------------------------------------

# Join the Pi to the tailnet. Opens a login URL; approve the device in the admin console.
tailscale-connect:
    ssh -t {{pi}} sudo tailscale up

# Serve the dashboard over HTTPS on the tailnet (needed to install it as a PWA).
tailscale-serve:
    ssh {{pi}} sudo tailscale serve --bg 8080
