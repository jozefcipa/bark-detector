# Next steps

Temporary: the remaining plan, moved out of the README as things get built. Delete sections as they land, then delete the file.

## Build order

1. **First run on the Pi:** `just provision` (whole playbook, starts `bark-detector.service`). Check:
   - the service is up and found the mic: `ssh bark systemctl status bark-detector`, `listening on bark_mic` in the log;
   - the dashboard at `http://192.168.0.51:8080` (or `http://bark:8080`): the status LED on GPIO14 (pin 8, GND pin 6) blinks 3 times at start, then every 30 s, fast while barking; press Test and the relay pin GPIO26 goes high for 3 s (`pinctrl get 26`, or a second LED on pin 37);
   - **N1**: RAM and CPU in `systemctl status`, inference time in the log's `stats` lines.
2. **Calibrate** `threshold`, `rms_floor`, `min_hits` (and the longest pause in the dashboard) against a few days of real use: see `TESTING_PHASE.md`. The lavalier is the weak spot (a phone at 50 cm reached only 0.41 at max gain): if real barks stay under the threshold, move the mic closer to where the dog barks or get an omnidirectional USB mic. Afterwards `detector_verbose: false` + `just deploy`.
3. **Relay**: wire the opto-isolated relay module (3.3 V logic) to GPIO26 (pin 37, GND pin 39; VCC per the module), then check with Test whether it's active high; if not, `relay_active_high: false`. Same behaviour: on for the whole episode, 10 min safety limit.
4. **Remote access** at `https://bark.cipa.haus` as an installable PWA, for selected people only (below). Access codes, tailnet (`100.80.213.63`), DNS record and the route in `dynamic.yml` are in; left: ship it to Oracle and test (step 5 below).
5. **Cleanup**: reserve the Pi's address in the router's DHCP; delete `TESTING_PHASE.md` and this file.

## Remote access (`bark.cipa.haus`)

Goal: the dashboard reachable from anywhere and installable as a PWA, usable only by people who were given a code. The bark Pi stays independent of the homelab: it reuses only the homelab's Oracle Traefik bastion, not its Caddy.

```
phone ── bark.cipa.haus (DNS → Oracle) ──▶ Traefik (no mTLS for this host) ── Tailscale ──▶ bark Pi :8080
```

Rejected: **Vercel + basic auth** (the API stays on the Pi anyway, so it still needs a public route and its own auth, plus CORS); **basic auth at the proxy** (installed PWAs on iOS handle the browser prompt badly, the manifest is fetched without credentials, one shared password can't be revoked per person); **Tailscale device sharing** (no code, but everyone must install and run Tailscale).

### 1. Access codes

Done (see CLAUDE.md, API). Create the codes with `just codes add <name>` once deployed. Open: should some people get view-only access (no Stop / Test / Quiet)?

### 2. Join the tailnet

`sudo tailscale up` on the bark Pi (the `base` role already installs Tailscale). Note its `100.x` address. If the tailnet has ACLs, allow Oracle → bark Pi on `tcp/8080`.

- In the Tailscale admin console, **disable key expiry** for the Pi, or it drops off the tailnet after ~180 days until someone logs it in again on site.
- The `100.x` address belongs to the device, not the network: it stays the same when the Pi moves from home to its final network, so the Traefik route needs no change. It only changes if the Pi rejoins as a new machine (removed from the console, SD card reflashed, `/var/lib/tailscale` wiped).

### 3. Route on the Oracle bastion

In the homelab repo, `public-proxy/traefik/dynamic.yml`, shipped with `just provision-oracle` (which restarts Traefik when it changed):

```yaml
tls:
  options:
    default: ...            # unchanged: mTLS for every other host
    public:                 # no clientAuth
      minVersion: VersionTLS12

http:
  routers:
    bark:
      rule: Host(`bark.cipa.haus`)
      entryPoints: [websecure]
      service: bark-pi
      priority: 100         # above the catch-all
      tls:
        options: public
  services:
    bark-pi:
      loadBalancer:
        servers:
          - url: http://100.80.213.63:8080   # bark Pi's tailnet IP
```

- Traefik picks TLS options by SNI, so only `bark.cipa.haus` skips mTLS; every other host keeps `default`.
- The existing `*.cipa.haus` wildcard cert covers it.
- Plain HTTP on the last hop is fine: it runs inside Tailscale's encryption.
- Use the tailnet IP, not the MagicDNS name: the Traefik container may not resolve tailnet names (the homelab route uses the IP for the same reason).

### 4. DNS

Cloudflare: `A bark.cipa.haus → 92.5.139.24`, proxy **off** (grey cloud), like the other names.

### 5. Test

- `curl -I https://bark.cipa.haus` → 200 without a client cert; `/api/state` → 401 without a code.
- `curl -I https://pihole.cipa.haus` → TLS handshake still fails without a cert.
- One browser with both open: browsers may reuse a connection across hosts sharing the wildcard cert; Traefik should answer `421` and the browser reconnect. Check it does.
- Install the PWA on a phone over mobile data and log in with a code.

## Requirements still to meet

- **N1** < 150 MB RSS, average CPU < 50 % of one core on the Zero 2 W. Measure in step 1.
- **N6** Public only at `bark.cipa.haus` behind access codes (was: LAN + Tailscale only). Codes are in; not public until the route lands.

## Later (not in the first version)

- **Audio clips per episode** (16 kHz WAV, ~32 KB/s) with playback in the dashboard, for checking false positives. Adds SD card writes; add once calibration needs it.
- **Exclusion classes**: ignore a hit if e.g. `Speech` or `Television` scores higher.
- **Custom classifier** on YAMNet's 1024-number embeddings, trained on clips from this device, if YAMNet alone gives too many false positives.
- **Cooldown after a force-closed episode**, if the relay must rest (today the next hit starts a new episode at once).
- **Notifications** (ntfy / Telegram) on long episodes.
