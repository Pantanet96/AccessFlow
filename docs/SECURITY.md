# Security notes

Details behind the summary in the [README](../README.md#security).

## Reporting a vulnerability

Please don't open a public issue. Use [Report a vulnerability](https://github.com/Pantanet96/AccessFlow/security/advisories/new): only the maintainer sees it. Say which version you run, how to reproduce the problem and what somebody could do with it. Leave out real passwords, tokens and people's data.

Fixes are made for the latest release only.

## Secrets

- `APP_SECRET_KEY` is mandatory: random, ≥32 characters. The app refuses to start with a weak/default key.
  Generate one with:
  ```bash
  python -c "import secrets;print(secrets.token_urlsafe(48))"
  ```
- Only in dev/test you can bypass the check with `ALLOW_INSECURE_SECRET=true`. Never in production: with an https `PUBLIC_BASE_URL` the app logs a warning at every start. To move off a weak key without losing the stored secrets, rotate it from Settings > System, set `APP_SECRET_KEY` to the new key and remove `ALLOW_INSECURE_SECRET` (a new key set by hand makes the encrypted settings unreadable).
- Application secrets (Plex token, SMTP password, Telegram token, Overseerr and Tautulli or Tracearr keys) are encrypted at rest with Fernet, using `APP_SECRET_KEY` as the key material.

## SuperAdmin account

If `SUPERADMIN_PASSWORD` is left empty or default, a random password is generated on first boot and written to `INITIAL_SUPERADMIN_PASSWORD.txt` in the data folder (only its path is logged). Log in with it, change it from `/profile` and delete the file: the app shows a warning until you do.

A new password needs at least 12 characters, must not contain the username or be a common password, and is capped at 72 bytes (bcrypt ignores anything longer). The password from the environment is accepted at first boot; the app checks it at each login and warns while it does not meet these rules.

### Login lockout

Five failed logins from one IP within 15 minutes lock that IP out, each time for longer: 5, 10, 15, 30, 60, 120, then 240 minutes. After a day without failures it starts again from 5. Failures on one username only slow that username down without blocking it, so nobody can lock the superadmin out on purpose. Counters live in memory and reset on restart.

### Two-step verification

Turn it on from `/profile` with any TOTP authenticator app. Once on, the code is asked after the password and after "Sign in with Plex" too: a Plex sign-in link can be phished (whoever started it gets the session when you approve it on plex.tv), the code stops that. You get 10 one-time recovery codes: store them away from the phone. Secret and codes are encrypted like the other secrets (see above).

Lost the phone and the codes? Set `SUPERADMIN_MFA_RESET=true`, restart, log in with the password, then remove the variable and turn it on again.

### Sessions

A sign-in lasts 14 days; activity does not extend it. Signing out, or changing the password, ends that account's sessions on every device.

## CSRF

Every form submission must come from the app's own pages: the browser's `Sec-Fetch-Site` header (https) or `Origin` header (plain http) is checked, and a request carrying neither is refused. Every current browser sends them; a browser extension that strips `Origin` will see "CSRF check failed".

## API

Off by default; see [API.md](API.md). Keys are 256 random bits, stored only as a hash, and making one asks for the password again. The API never reads the session cookie, so a page elsewhere can't use your sign-in to call it. A key works only while the superadmin who made it is active; changing the password does not revoke it, so revoke the keys too if you think somebody got into your account. Each key is read only unless you choose otherwise, and what can't be undone (removing people, broadcasts) needs a separate choice; no key can touch settings, backups, passwords, roles, other keys or a superadmin. What a key does is in the activity log with the key's name. The [MCP server](API.md#ai-assistants-mcp) is the same API: give an AI assistant a read only key, unless you confirm each of its actions. Restoring a backup removes the keys that are no longer valid and does not turn the API back on.

## Reverse proxy / IP spoofing

`FORWARDED_ALLOW_IPS` tells uvicorn which source IPs are allowed to set `X-Forwarded-*` headers. Set it to your reverse proxy's IP or subnet (e.g. `172.18.0.0/16`).

Do **not** leave it as `*` on an app exposed directly to the internet: a spoofable `X-Forwarded-For` header would let an attacker bypass the per-IP login lockout.

The image also honors `X-Forwarded-Proto` (`--proxy-headers`), so behind an HTTPS proxy generated URLs come out as `https`. When `PUBLIC_BASE_URL` starts with `https://`, the session and sign-in cookies get the `Secure` flag and the `__Host-` prefix automatically: no other subdomain can set or overwrite them. Switching `PUBLIC_BASE_URL` between http and https signs everyone out once.

## Integrations

Plex, Overseerr and Tautulli or Tracearr URLs are set by the superadmin and trusted as such: private addresses are allowed, because Overseerr usually runs on one (`http://overseerr:5055`).

Tautulli's API key gives full control of Tautulli, and it has no read-only one. AccessFlow uses four of its commands, all of which only read, and refuses any other in the code; the key travels in the body of the request, not in the address, so it doesn't end up in the logs of a proxy. Tracearr's public API only reads. Neither follows redirects, and changing the address asks for the key again, so a saved key can't be sent elsewhere. Who watched what is not stored: only the daily scores and the date of each person's last viewing.

For plans by the hour, on credit or with a limit of streams, AccessFlow asks the Plex server once a minute what is playing, with the Plex token it already has. Titles are neither stored nor logged: only how much is left, and in the activity log that a stream was stopped and why. While somebody is allowed to finish a video, its Plex number is kept until it ends. People without such a plan are ignored, and with no such plan in use Plex is not asked.

## Container image

- The image never contains `.env`, `data/`, or `*.db` files — they're excluded via `.dockerignore`, so a leaked/pushed image can't leak your secrets or database.
- Data persists only in the `appdata` volume mounted at `/data` (database + backups).
- The container runs as an unprivileged user (uid `10001`): make sure the `/data` volume is writable by that uid.
