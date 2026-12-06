# bark-detector. Everything runs on your laptop; provision and deploy reach the Pi through Ansible.
#
#   just dev           dashboard + fake API at http://localhost:5173
#   just detect        live detector on this machine's mic
#   just provision     configure a fresh Pi with Ansible
#   just deploy        build the dashboard and ship the app to the Pi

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

# Run all tests: dashboard, then detector.
test:
    #!/usr/bin/env bash
    set -euo pipefail
    (cd dashboard && npm test)
    # model test is skipped until `just detector-setup` has made the venv and downloaded YAMNet
    py=python3; [ -x detector/.venv/bin/python ] && py=.venv/bin/python
    (cd detector && $py -m unittest discover tests)

# Type-check and build the dashboard into dashboard/dist.
build:
    cd dashboard && npm run build

# --- detector (local) --------------------------------------------------------

# Create detector/.venv and download YAMNet + its class map (listed in detector/models.txt) into detector/models.
detector-setup:
    #!/usr/bin/env bash
    set -euo pipefail
    cd detector && python3 -m venv .venv && .venv/bin/pip install -q -e .
    mkdir -p models
    while read -r name url; do curl -sSfLo "models/$name" "$url"; done < models.txt

# Listen on this machine's default mic and log hits and episodes. Add -v for near misses (bark 0.1+ with the top class).
detect *args:
    cd detector && .venv/bin/python -m bark_detector {{args}}

# Score a 16 kHz mono WAV, e.g. `just classify ../recordings/x.wav` (path relative to detector/).
classify wav:
    cd detector && .venv/bin/python -m bark_detector classify {{wav}}

# --- provision + deploy (Ansible, from this machine) ------------------------

# Build the dashboard and configure the Pi from scratch. Extra args pass through, e.g. `just provision --check`.
provision *args: build _ansible
    cd ansible && ansible-playbook site.yml {{args}}

# Build the dashboard and ship app code, model and dashboard to the Pi (restarts the service if they changed).
deploy: build _ansible
    cd ansible && ansible-playbook site.yml --tags app

# Dashboard access codes on the Pi: `just codes add <name>` (prints the code once), `just codes list`, `just codes rm <name>`.
codes *args:
    ssh rpi@bark sudo -u bark-detector /opt/bark-detector/venv/bin/python -m bark_detector -c /etc/bark-detector/config.toml codes {{args}}

_ansible:
    #!/usr/bin/env bash
    if ! command -v ansible-playbook >/dev/null 2>&1; then
      echo "✗ ansible-playbook not found, install it first: brew install ansible" >&2
      exit 1
    fi
