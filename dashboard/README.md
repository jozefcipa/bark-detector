# Dashboard

React + TypeScript + Vite. The detector serves the built dashboard and its JSON API at `http://<pi>:8080` (`http://localhost:8090` on a laptop). It's an installable PWA, in English and Slovak, with light and dark themes.

![The Live page while the dog is barking](../docs/dashboard.png)

| Route | Shows |
|---|---|
| `/` Live | animated dog, status, relay on/off, bark probability, **Stop relay**, **Test relay**, **Quiet mode**, last-24 h timeline, recent episodes |
| `/history` | a day's timeline, a month calendar shaded by number of episodes, that day's episodes |
| `/settings` | quiet hours, appearance (system / light / dark), language (English, Slovak) |

## Relay and quiet mode

The relay is on while an episode lasts, unless quiet mode is on or Stop relay was pressed during it. Test turns it on regardless.

| Control | Behaviour |
|---|---|
| **Episode** | Relay turns on at the first hit and **stays on for the whole episode**, until 3 s of calm (or the 10 min limit). |
| **Stop relay** | Turns the relay off right away and keeps it off **for the rest of the current episode**. Detection and recording carry on; the next episode turns it on again. Ignored while the relay is off or a test is running. |
| **Quiet mode** | While quiet, the relay never turns on. Detection and recording carry on; episodes are saved with `quiet = 1` and shown greyed out. |
| **Nightly schedule** | Quiet between `quiet_from` and `quiet_to` (default 22:00–07:00, may cross midnight), in the Pi's local time. Set in Settings. |
| **Manual quiet toggle** | Flips the current state **until the next schedule boundary**, like a thermostat override. Quiet on at 15:00 lasts until 22:00, where the schedule takes over (and stays quiet until 07:00). Quiet off at 23:00 lasts until 07:00. Toggling back to what the schedule says simply clears the override. |
| **Test relay** | On for 3 s, then back to the rule. Works in quiet mode. Creates no episode. |

Each saved episode records whether quiet mode was on and whether Stop relay was pressed, so the history answers "why was the relay off at 14:02?".

## Access codes

Everyone enters an access code once per device (an installed PWA counts as its own device). Each person gets their own code, so one can be revoked without bothering the rest:

```bash
just codes add <name>    # prints the new code once: send it to that person
just codes list          # names and creation dates
just codes rm <name>     # revoke at once
```

The browser stays logged in as long as the app is opened at least every 60 days. The code screen is a password field, so password managers offer to save the code.

## Development

```bash
just install && just dev     # UI at http://localhost:5173 against a fake API; access code: dev
```

The fake API (`mock/server.ts`) has 90 days of fake history and a fake dog that barks 20 s out of every 90 s.

- **Against the real detector on your laptop:** `just detect` in one terminal, `npx vite` here in another. Make yourself a code first: `just detect codes add me`.
- **Against the Pi:** `API_URL=http://bark:8080 npx vite`.
