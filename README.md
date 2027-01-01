<div align="center">
  <img src="docs/logo/accessflow_icon.png" width="120" alt="AccessFlow logo">
  <h1>AccessFlow</h1>
</div>

**Self-hosted portal to manage invites for your Plex users.**

FastAPI + Jinja2/HTMX + SQLite, shipped as a single Docker container that sits behind your reverse proxy.

[![Latest release](https://img.shields.io/github/v/release/Pantanet96/AccessFlow?logo=github)](https://github.com/Pantanet96/AccessFlow/releases/latest)
[![CI](https://github.com/Pantanet96/AccessFlow/actions/workflows/ci.yml/badge.svg)](https://github.com/Pantanet96/AccessFlow/actions/workflows/ci.yml)
[![Docker Image](https://img.shields.io/badge/docker-pantanet96%2Faccessflow-2496ED?logo=docker&logoColor=white)](https://hub.docker.com/r/pantanet96/accessflow)
[![Docker Pulls](https://img.shields.io/docker/pulls/pantanet96/accessflow?logo=docker&logoColor=white)](https://hub.docker.com/r/pantanet96/accessflow)
![Python](https://img.shields.io/badge/python-3.12-blue?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-async-009688?logo=fastapi&logoColor=white)
[![License: MIT](https://img.shields.io/badge/license-MIT-brightgreen)](LICENSE)

**[Full documentation](docs/GUIDE.md)**

## What problem does it solve?

You share your Plex server with friends, family or other people, and keeping track of it by hand gets messy: who has been invited, who accepted, who still has access to which libraries, and when each person's access ends.

AccessFlow does that for you: it invites people to Plex, gives each one a plan with an expiry date, reminds them before it runs out, and removes their library access when it does.

## What it does

**Invite → Assign a plan → Remind → Suspend**

Invite someone from the portal, give them a plan (free, trial or timed), get a reminder before their access expires, and have their libraries unshared automatically if it lapses. Paid plans are supported too, by month, by the hour or on credit, with renewals you confirm by hand.

- **Invites** — send the Plex invite and a guide email from the portal; unaccepted ones expire after 30 days and the share is withdrawn
- **Plans and expiry** — free, trial and custom timed plans; each plan sets which libraries the user can see
- **Hours and credit** — plans paid by what is watched: AccessFlow counts the time on Plex, warns before it ends and stops the video when it is over (stopping needs Plex Pass); the dashboard lists who has finished
- **Simultaneous streams** — a limit for each plan
- **Time for free** — give days, hours or credit to one person or to everybody, with a preview
- **Automatic reminders** — expiry notices via email, Telegram and push, on a configurable schedule
- **Automatic suspension** — past the grace period, libraries are unshared; access comes back when the user is renewed
- **Overseerr / Jellyseerr** — request permissions follow the plan and the Plex access
- **Appreciation** — with Tautulli or Tracearr connected, how much your contents are appreciated from 0 to 100, and who has stopped watching
- **API and AI assistants** — an [API](docs/API.md) with read only or read and write keys, and an MCP server for assistants such as Claude
- **Multiple managers** — several admins or moderators can each look after their own users
- **Secure login** — optional two-step verification (TOTP), login lockout, password rules
- **Also** — Telegram bot, reports, audit log, nightly backups, 4 themes, six languages (English, Italian, French, German, Spanish, Portuguese)

## Screenshots

| Dashboard | Users |
|---|---|
| ![Dashboard: who has finished the hours, payments to confirm and to collect](docs/screenshots/Index.png) | ![Users, with plan, expiry and manager](docs/screenshots/Users.png) |

| Plans | Appreciation |
|---|---|
| ![Plans: by time, by the hour and on credit](docs/screenshots/Plans.png) | ![Appreciation: the score of the server and of each library](docs/screenshots/Appreciation.png) |

| Collect | Reports |
|---|---|
| ![Collect: who has to pay](docs/screenshots/Requests.png) | ![Reports: earnings and plans](docs/screenshots/Reports.png) |

On the phone: what a user sees, the dashboard, a user's page.

![AccessFlow on a phone](docs/screenshots/Phone.png)

Four themes (Rame, Inchiostro, Muschio, Neon), switchable from Settings, along with your own name and logo.

![The four themes](docs/screenshots/Themes.png)

## Quick start

```bash
cp .env.example .env   # fill in the secrets, never commit the real .env
docker compose up -d
```

App at `http://localhost:8000`, meant to sit behind your reverse proxy. The image is `pantanet96/accessflow` on Docker Hub; on Unraid use the [Community Applications template](docs/UNRAID.md).

To upgrade, first make a backup and download it (Settings → Backup and restore), then run `docker compose pull && docker compose up -d`.

> **Coming from 1.x?** Version 2.0 changes the database, and older versions don't start on it afterwards. With a backup you can [go back](docs/GUIDE.md#going-back-to-an-older-version).

## Documentation

Roles, plans, workflows, deploy details, security, configuration, background jobs, backups, translations and local development are in the **[full guide](docs/GUIDE.md)**. API and MCP server: [docs/API.md](docs/API.md). Security details: [docs/SECURITY.md](docs/SECURITY.md). Getting your notification emails delivered (SPF/DKIM/DMARC): [docs/EMAIL_DELIVERABILITY.md](docs/EMAIL_DELIVERABILITY.md).

## Star history

<div align="center">

<a href="https://www.star-history.com/?repos=Pantanet96%2FAccessFlow&type=date&legend=bottom-right">
 <picture>
   <source media="(prefers-color-scheme: dark)" srcset="https://api.star-history.com/chart?repos=Pantanet96/AccessFlow&type=date&theme=dark&legend=bottom-right&sealed_token=7pn5QW3-5HwuMjENDf7dMNWBS8PY8uTXvGhJQ-SqfBR5y37WqTlzXtoDCCdQpn035pmW3NYFrWwnCydotXrVlKqCSSBB0pkojtaMoHExQ_bRn2HdnYm4lVUjmQ85VwEb2du3HQfyMUMJc5nrC9VIrGIaGkDulFKtyv4gFPlQAgoKwsJGIos4MS8l0tbi" />
   <source media="(prefers-color-scheme: light)" srcset="https://api.star-history.com/chart?repos=Pantanet96/AccessFlow&type=date&legend=bottom-right&sealed_token=7pn5QW3-5HwuMjENDf7dMNWBS8PY8uTXvGhJQ-SqfBR5y37WqTlzXtoDCCdQpn035pmW3NYFrWwnCydotXrVlKqCSSBB0pkojtaMoHExQ_bRn2HdnYm4lVUjmQ85VwEb2du3HQfyMUMJc5nrC9VIrGIaGkDulFKtyv4gFPlQAgoKwsJGIos4MS8l0tbi" />
   <img width="600" alt="Star History Chart" src="https://api.star-history.com/chart?repos=Pantanet96/AccessFlow&type=date&legend=bottom-right&sealed_token=7pn5QW3-5HwuMjENDf7dMNWBS8PY8uTXvGhJQ-SqfBR5y37WqTlzXtoDCCdQpn035pmW3NYFrWwnCydotXrVlKqCSSBB0pkojtaMoHExQ_bRn2HdnYm4lVUjmQ85VwEb2du3HQfyMUMJc5nrC9VIrGIaGkDulFKtyv4gFPlQAgoKwsJGIos4MS8l0tbi" />
 </picture>
</a>

</div>
