# AccessFlow guide

Full reference. For the short version see the [README](../README.md).

## Contents

- [How it works](#how-it-works)
  - [Roles](#roles)
  - [Plans](#plans)
  - [Typical workflows](#typical-workflows)
  - [Hours and credit](#hours-and-credit)
  - [Streams at the same time](#streams-at-the-same-time)
  - [Push notifications](#push-notifications)
  - [Appreciation](#appreciation)
  - [Other automations](#other-automations)
- [Deploy](#deploy)
  - [Upgrading](#upgrading)
  - [Unraid](#unraid)
- [Security](#security)
- [Configuration](#configuration)
  - [Your own name and logo](#your-own-name-and-logo)
  - [API for other programs](#api-for-other-programs)
  - [Identity shown to Plex](#identity-shown-to-plex)
- [Background workers](#background-workers)
- [Backups](#backups)
  - [Restoring a backup](#restoring-a-backup)
  - [Going back to an older version](#going-back-to-an-older-version)
- [Notification emails](#notification-emails)
- [i18n](#i18n)
- [Local development](#local-development)

## How it works

Manages the lifecycle of a Plex server's users: who has access, what plan they're on,
when it expires, who collects the payment. The idea is to stop having to track "who
owes me and when" by hand.

### Roles

- **SuperAdmin** — full access, local login (username/password). The only one who changes the
  settings and creates plans.
- **Admin** — manages all the users: invites, plan of each one, renewals, libraries, removal. Sees
  the reports.
- **Moderator** — manages *only the users assigned to them* (their "clients") and
  collects their payments. Cannot touch free plans or global settings.
- **User** — sees only their own subscription.

Every regular user has a **manager** (an Admin or Moderator): the person who brought
them in and collects their payments. This way multiple people can manage their own
users under the same server, each one seeing only their own.

### Plans

By default only two special plans exist:

- **Family & Friends** — free, never expires.
- **Trial** — timed trial period (max 30 days). When it ends it can be moved to a
  paid plan or extended (see "Trial expired" below).

**Paid plans** (with custom price and duration) are created by the SuperAdmin as
needed from the Plans page — there are no predefined ones. They can last a time (months or
days) or be paid by what is watched: see [Hours and credit](#hours-and-credit).

### Typical workflows

**1. Adding a new paying user**
   1. The admin invites the person on Plex from the portal (sends the Plex invite and a guide email).
   2. The person accepts and logs in with their own Plex account (PIN flow, no password to manage).
      An invite not accepted within 30 days expires and the Plex share is withdrawn; the
      admin, or the future user's manager, can extend it by 30 days from the home page.
   3. They're assigned a paid plan → the subscription starts and the **initial payment
      is recorded right away** (it goes into the reports as revenue).
   4. It's also possible to pay several months in advance: you set the number of
      periods and the expiration is calculated accordingly.

**2. Renewal (two-step)**
   1. At expiration the manager creates a **renewal** → it stays *pending* until collected.
   2. When the client pays, the manager marks it as paid, indicating the **payment
      method** (e.g. "PayPal", "cash"). Only then is the expiration extended and the
      revenue counted.
   - Multiple periods can be renewed at once.
   - When a **user** asks for the renewal, their manager is told right away by
     email/Telegram (the admins, if there is no active manager; at most once a day per
     subscription). When it's marked as paid, the user gets a confirmation with the new
     expiry date.

**2b. Trial expired**
   - From the user page, **Renew trial** offers two options:
     - **Switch to a paid plan**: choose the plan and the periods → a *pending* renewal
       is created, then it follows the two-step renewal above. Paid time starts when
       it is marked as paid, and access is restored then. Moderators can do this for
       their own users.
     - **Extend the trial** by 1–30 days (admins only), counted from today if it has
       already expired. Access is restored.
   - The trial has its own reminders. To show prices in them, tick **Show its price in
     the end-of-trial messages** on the paid plans you offer (Plans page).

**2c. Someone doesn't renew**
   - Access lasts through the whole expiry day (plus the grace days). The day after, the
     libraries are hidden, but the user stays on the Plex server until an admin removes them.
   - If they tell you they are leaving, press **Won't renew** on their page or in Collect.
     Access stays until the expiry date, with no more reminders; the grace days don't
     apply. A renewal waiting for payment is cancelled. The same place on their page lets
     you undo it.
   - The home page lists who is **to remove from the server**: from the day after expiry
     for who won't renew, after **15 days** for everyone else. Admins tick one or more
     people and remove them. For the ones after 15 days, the manager and the admins also
     get one reminder (email/Telegram).
   - Removing someone keeps their page, payments and history in AccessFlow. If Overseerr
     is connected, their Overseerr user is deleted, with their requests.
   - To bring someone back, renew from their page: when it is marked as paid, access is
     restored and Plex sends them a new invite to accept.

**2d. Give time for free**
   - For a server that was down, or as a present: in **Users**, press **Select**, tick the people
     (filter by plan or label first, if it helps) and press **Give time** (admins only). For one
     person the same link is on their page, **Subscription** tab, under the expiry date.
   - Give days and, to who has a plan that counts them, hours or credit. A page shows each old and
     new date, and who is skipped and why, before anything changes: no subscription, no expiry
     date, no longer on Plex, already finished. A box includes who has already finished: the days
     start from today and access comes back.
   - The reason is kept in the activity log and, if you leave **Tell them with a message** ticked,
     written in the message with the new date.
   - It isn't a payment: the reports don't count it, the person's **History** shows it. Somebody
     marked **Won't renew** stays so.

**3. Expiration reminders (automatic)**
   - A daily job checks who's about to expire and sends reminders via **email** and
     **Telegram** (default: 7/3/1 days before, and 0/3 days after for overdue follow-ups).
   - Reminders are deduplicated (they don't repeat on the same day).
   - Once a week the manager receives the list of who to collect from; the superadmin gets
     the one of the people without a manager. Day and on/off are in the profile.

**4. Reports**
   - User count per plan + revenue summary: previous month / collected this
     month / to be collected this month / next month's projection.
   - Every euro in the reports comes from a recorded payment (initial setup or a paid renewal).

**5. Telegram**
   - Users link their own Telegram account to the portal to receive reminders.
   - Admins can send broadcasts (email, Telegram and a notice in the app) to everyone or to
     the users picked by status, plan, label, manager and role. A confirmation page shows the
     recipients and the finished email before anything is sent. The subject is optional: it
     is also the title of the push notification.

**6. Keep track of a person**
   - The **History** tab of the user page lists payments, access changes and messages in
     date order. Messages go back as far as the notification retention (Settings).
   - **Notes** and **labels** are for whoever manages the user (the admins and their own
     manager); the user never sees them. A moderator deletes only the notes they wrote.
   - A label exists as long as somebody has it. To tag several people, use **Select** in
     the users list; the same labels work there as a filter and in the broadcasts.
   - **Friends and family?** next to a user without a plan gives them the Family & Friends
     plan after a confirmation (admins only). It never replaces an existing plan.
     **Assign plan** next to it opens the plan form on their page.
   - **Libraries** (admins only) is a table of who sees what on Plex. Tick or untick, for
     one person or for everybody listed, then **Save**: Plex is updated in the background.
     The highlighted boxes differ from the plan, and one click on the row goes back to it.
     At least one library must stay; to take them all away, suspend the access. The table
     shows what AccessFlow shares: a change made directly on Plex is not listed here.
   - **Temporary access** (user page, **Access** tab, admins only) gives extra libraries up
     to a day, included. A box in the form sends the person a message right away. They also
     get a notice 3 days before the end (at the next daily check, if fewer are left). The
     daily check takes the libraries away the day after, and tries again if Plex does not
     answer. Ticking a library in the normal list makes it permanent.

**7. Use it as an app**
   - Everyone (staff and users) can install the site on their phone or computer:
     it gets its own icon and opens full screen, without the browser bars.
   - Android / Chrome: menu → **Install app** (or **Add to Home screen**). iPhone /
     iPad: open it in **Safari** → Share → **Add to Home Screen**. Desktop
     Chrome / Edge: the install icon in the address bar.
   - **Profile → Account** has an Install button (or the iPhone steps).
     The home page shows a small banner with the same offer, only where the app
     can be installed and isn't yet; closed with ✕, it doesn't come back on that
     device.
   - The site must be reached over **HTTPS** (your reverse proxy), otherwise the
     browsers don't offer the install.
   - It's the same site, always online: no offline mode.

### Hours and credit

Two kinds of paid plan where people pay for what they watch, next to the ones by month:

- **By the hour**: an amount of hours at a price, to be used within the plan's duration (20 hours,
  5 €, 3 months).
- **Credit**: a top-up of money that goes down by a price per hour while they watch (10 €, 0.25 €
  per hour). The duration can be left empty: then it has no last day. One person can have a price
  per hour of their own, on their page.

A **trial** can have hours too, besides the days: whichever ends first ends it.

**How it counts.** Once a minute AccessFlow asks the Plex server what is playing and takes the
minutes off. Only video that is really playing counts: not while it is paused, and not music. Two
videos at the same time count twice. If AccessFlow or Plex is off, that time is not counted. When
nothing is left they get one more minute, so nobody sees less than what they paid for.

**Who is counted.** Only people with one of these plans. If nobody has one (or a limit of streams,
below) Plex is not asked at all. What is kept is how much is left and how much there was after the
last top-up: never what they watched.

**Paying.** These plans start full and already paid, like any first payment. A renewal adds its
hours or credit to what is left, when it is marked as paid; the duration is added to the last day.
**What is left**, on the person's page, is for corrections and records no payment.

**Messages.** One when a fifth is left, one at half an hour, one when it is finished, on the
channels the person accepts. Their own page shows what is left.

**At the end** the plan says what happens. There are no grace days: it was paid beforehand.

| When nothing is left | What they see |
|---|---|
| Stop every video with a message, the libraries stay | They still browse Plex, but each video is stopped within a minute or two |
| Stop the video and take the libraries away | The video stops with the message; about a minute later the libraries disappear, until they pay or you give them more |

**Let them finish what they are watching** waits for the end of that film or episode, and doesn't
count it; for a day and a half at most, so a film left paused doesn't hold the door open. In both cases the subscription is expired, so the person is in Collect as usual.

**Who has finished** is at the top of the home page, for admins and for the person's manager:
name, plan, since when, and whether they asked to renew. They leave the list when they renew or
are given more. No message is sent to the staff.

Good to know:

- **Stopping a video needs Plex Pass** on the server's account. Without it only taking the
  libraries away works, and the home page and Settings → Jobs say so for a day. The message is shown by Plex: some apps don't
  show it, and the video just stops.
- People are recognized by their Plex account. Managed users of a Plex Home (without an account of
  their own) can't be counted or stopped.
- To move somebody between two plans of the same kind keeps what is left. From a plan by month to
  one of these, the new one starts at once.

### Streams at the same time

Any plan can have a limit of videos played at the same time (Plans → **Streams at the same time**;
empty = no limit). When there are too many for more than a minute, the newest one is stopped with a
message. Paused videos and music don't count. It needs Plex Pass too, and stores nothing.

If you already do this with a Tracearr rule, keep only one of the two.

### Push notifications

A third channel next to email and Telegram. Everyone turns it on in **Profile →
Notifications on this device**, separately on each phone or computer; **Send a
test** checks that it works.

- **https is required**, as seen by the browser. A reverse proxy (nginx, Nginx
  Proxy Manager) that serves https and talks http to the container is fine;
  opening the app by its local `http://` address is not.
- **iPhone / iPad** (iOS 16.4 or later): only from the installed app. Safari →
  Share → **Add to Home Screen**, open AccessFlow from there, then turn them on.
- The container must be able to reach the internet: messages go, encrypted,
  through the browser vendor's push service (Google, Apple, Mozilla, Microsoft).
- Signing out turns them off on that device. Changing the password or turning on
  two-step verification pauses every device until its owner signs in there again.
- If the site's address changes, everyone has to turn them on again.
- In the sent notifications, "Sent" means the push service took the message, not
  that it was read.

### Appreciation

How much what is on the server is appreciated, from 0 to 100, and who has stopped watching. It
needs [Tautulli](https://tautulli.com) or [Tracearr](https://github.com/connorgallopo/Tracearr)
(2.7 or later), which already record what gets watched: the superadmin connects one of them in
**Settings → Viewings** with its address and API key. The page then appears in the menu for
whoever can see the reports.

The score looks at the last 90 days and is made of four parts, all shown on the page:

| Part | What it measures | Weight |
|------|------------------|--------|
| Who watches | Of the people with access, how many watched something | 30 |
| How often they come back | In how many of the 13 weeks each of them watched something, on average | 20 |
| They go on with what they start | Of the titles started: films seen to the end, series for at least 3 episodes. What was started in the last 14 days counts only if they went on | 30 |
| New titles find someone | Of the titles added between 30 and 120 days ago, how many somebody watched since. Left out if fewer than 5 were added | 20 |

- Whoever came with an invite counts from the first viewing or, without one, after two weeks, and
  only for the weeks since they came.
- Everybody counts the same, however much they watch. Only people who have access and are known to
  the source count; the owner of the server doesn't.
- A score needs at least 5 people who watched something. The same goes for each library, where
  "Who watches" is shown but not counted: few people having children doesn't make a library worse.
- It is compared with three months earlier. Fewer than 10 points up or down are shown as stable.
- **Not watching for a while** lists who has access and hasn't used it for 30, 60, 90 or 180 days.
  It is only a list: nobody is written to, suspended or removed because of it.
- Music and photo libraries are not counted.
- **Leave out of Appreciation**, on the person's page (**Access** tab, admins only), is for whoever
  would only distort the score: an account used by a program, or a relative who rarely watches. They
  are left out of the score, of the number of people and of the list; nothing else changes. The next
  reading also recalculates the last three months without them, so the trend doesn't jump. The bottom
  of the page says who is left out.

The viewings are read once a day (Settings → Jobs changes the time; **Read now** on the page does it
at once). AccessFlow only reads, slowly on purpose, and keeps the daily results and the date of each
person's last viewing: not who watched what. Choosing **Nothing (off)** forgets the key and hides both; they
come back if you connect one again.

If Tracearr watches several Plex servers, the one with the same name as the server connected to
AccessFlow is used.

### Other automations

Audit log of every action (filter it by person, action and dates), soft-delete with orphan protection,
automatic backup of the SQLite database, downloadable from Settings → Backup and restore (see
[Backups](#backups)).

## Deploy

The image is published on Docker Hub (**public** repo): `pantanet96/accessflow`.

```bash
cp .env.example .env   # fill in the secrets, never commit the real .env
docker compose up -d
```

App at `http://localhost:8000`, behind your reverse proxy (NPM / Traefik / Caddy).
Health check: `GET /healthz`.

`docker-compose.yml`:

```yaml
services:
  app:
    image: pantanet96/accessflow:latest
    env_file: .env
    ports:
      - "8000:8000"
    volumes:
      - appdata:/data
    restart: unless-stopped
volumes:
  appdata:
```

> The image honors `X-Forwarded-Proto` (`--proxy-headers`), so behind an HTTPS proxy URLs come out as `https`.

### Upgrading

1. Settings → Backup and restore: make a backup and download it.
2. `docker compose pull && docker compose up -d`.

The database is updated by itself at the first start. If the [changelog](../CHANGELOG.md) of the
version says "Back up the database before updating", as 2.0.0 does, older versions don't start on
it afterwards: the backup is the only way to
[go back](#going-back-to-an-older-version).

### Unraid

Ships a Community Applications template → [UNRAID.md](UNRAID.md).

## Security

- `APP_SECRET_KEY` is mandatory (random, ≥32 chars) — the app won't start without one.
- SuperAdmin password auto-generates on first boot if left blank (written to a file in the data folder); change it from `/profile` → Security.
- Optional two-step verification (TOTP), asked after both the password and the Plex sign-in, with one-time recovery codes.
- Failed logins lock the IP out for longer each time (5 min up to 4 h); new passwords need 12+ characters.
- Set `FORWARDED_ALLOW_IPS` to your reverse proxy's subnet — never `*` on a directly exposed app.
- Runs as an unprivileged container user; secrets are encrypted at rest.

Full details → [SECURITY.md](SECURITY.md).

## Configuration

Everything via environment / `.env` — see [.env.example](../.env.example).

### Your own name and logo

Settings → Appearance. The name (30 characters at most) and the logo replace
AccessFlow on the sign-in page, in the menu, in the browser tab, on the icon of
the installed app, in push notifications, in the bot's replies and, for the
name, in emails and in the authenticator app of whoever turns on two-step
verification from then on. In emails the sender name set in the Email section
comes first.

PNG, JPG or WebP; not SVG, which can carry scripts. The browser resizes the
picture to 512×512, so any size works. Both are stored in the database and are
part of the backups. The bot's own name and photo are set in Telegram, with
@BotFather.

Phones and computers that already have the app installed may keep the old name
and icon until it is installed again.

### API for other programs

Settings → API gives automations, scripts and AI assistants (MCP) access with a key: read only, read and
write, or everything. Off by default → [API.md](API.md).

### Identity shown to Plex

Every request the app makes to Plex carries `AccessFlow` as product, device and
device name, so `plex.tv` → Settings → Authorized Devices and Tautulli's logs
name the app instead of `Linux` + the container hostname. The platform *version*
is left alone and reports the host kernel release (a container shares the host
kernel), so you end up with e.g. `AccessFlow / 6.6.78-Unraid`.

Running more than one instance against the same Plex account? Give each a
distinct device name so you can tell their tokens apart when revoking one:

```yaml
services:
  app:
    environment:
      PLEXAPI_HEADER_DEVICE_NAME: "AccessFlow-staging"
```

Leave `PLEXAPI_HEADER_PRODUCT` as is — Plex and Tautulli group activity by
product, and changing it splits your own history in their dashboards.

## Background workers

The web container also runs, in-process: a daily APScheduler job at the `NOTIFY_HOUR`
hour (expiration scan and reminders, auto-suspension, expired invites, manager digests),
Plex reconciliation and DB backups every few hours, the daily reading of the viewings if
Tautulli or Tracearr is connected, what is playing every minute (only if a plan by the hour, on
credit or with a limit of streams is in use), and the Telegram bot in polling mode.
Dates, reminders and report months follow the `TZ` timezone.
They're toggled with `ENABLE_SCHEDULER` / `ENABLE_BOT`.

**Settings → Jobs** shows how the last run of each job went and the reason when something
went wrong; the superadmin also gets an alert on the home page until the job runs cleanly.

## Backups

The database is backed up on a schedule (Settings → Jobs) into `/data/backups`; the newest
`BACKUP_KEEP` files are kept (default 14). **Settings → Backup and restore** lists them,
downloads them and makes one on the spot. They sit on the same disk as the database, so keep a
downloaded copy somewhere else. Each download is written to the audit log.

A backup contains everything (users, payments, settings). Two things are **not** in it: the
`.env` file and `APP_SECRET_KEY`. Save the key separately: without the one in use when the
backup was made, the Plex token, the mail password and the other saved settings can't be
read and must be entered again.

### Restoring a backup

**From the app:** Settings → Backup and restore → **Restore** next to a backup, or
**Restore from a file** for one you downloaded. AccessFlow checks it, tells you what it found and
asks for your password. The current database is saved first (top of the list), the site stops for
a few seconds, and everybody signs in again. You sign in with the password you had at the time of
the backup.

- Behind nginx, a large file may be refused with "413": raise `client_max_body_size`.
- If a background job or a bulk send is running, the restore doesn't start: try again shortly.
- Reminders sent after the backup may go out again: AccessFlow no longer knows about them.

Restore with the same AccessFlow version or a newer one, never an older one: a newer version
updates the database by itself.

**By hand**, if the app doesn't start or you can't sign in:

1. **Stop the container** (`docker compose stop`, or Stop on Unraid). Never replace the file while
   the app is running.
2. In the data folder (`/mnt/user/appdata/accessflow` on Unraid, otherwise the volume mounted
   on `/data`), move the current files away: `app.db`, `app.db-wal` and `app.db-shm`. The last two
   may not exist, but if they do they **must not stay**: they belong to the old database and would
   damage the restored one.
3. Copy the backup there and name it `app.db`.
4. Make it writable by the app: `chown 10001:10001 app.db`.
5. Check that `APP_SECRET_KEY` is the one in use when the backup was made, then start the
   container.

With `docker compose`, from the folder of `docker-compose.yml` and with the backup in it:

```bash
docker compose stop
docker compose run --rm --no-deps -T -u 0 app sh -c '
  cd /data && mkdir -p before-restore &&
  for f in app.db app.db-wal app.db-shm; do [ ! -e $f ] || mv $f before-restore/; done &&
  cat > app.db && chown 10001:10001 app.db' < app-YYYYMMDD-HHMMSS-ffffff.db
docker compose up -d
```

### Going back to an older version

When the changelog of a version says "Back up the database before updating" (or, before 2.0.0,
mentions a migration), the older versions no longer start on the updated database (`Can't locate revision` in the log). So **make a backup before updating**.
To go back, restore that backup by hand with the steps above (the app can't: it would update it again) and start the older version, setting its
tag (e.g. `pantanet96/accessflow:1.9.10`, the last one before 2.0.0) instead of `latest`. What was recorded after the backup
is lost. If no version in between changes the database, changing the tag is enough.

### After a restore

Once everything looks right, delete `before-restore` (manual restore only). Changes made on Plex after the backup are
not undone: check the users' access, then run the jobs from Settings → Jobs. API keys made after
the backup are gone (make new ones); revoked ones stay revoked, except with a manual restore.

## Notification emails

Two layers, edited in different places:

- **The copy** is per type, per channel and per language, and an admin can
  override any of it from **Settings → Templates** without
  touching the code. Built-in defaults live in
  `app/services/notification_templates.py`.
- **The layout** around that copy is `app/templates/email/_layout.html`:
  hand-written table HTML with the wordmark, the card, the footer and the
  dark-mode rules. Edit it directly -- there is no build step. Its own
  header comment explains the constraints to respect (tables, inline
  styles, no webfont or remote image) and why it is not generated by a
  tool such as MJML.
- **The blocks** a template can call, from `app/services/email_blocks.py`,
  so nobody has to hand-write table markup they cannot test:

  | Block | Renders |
  |---|---|
  | `{{ button(url, "Rinnova") }}` | The one action the message asks for. Nothing at all unless the URL is `http(s)`. |
  | `{{ notice("Testo", "warn") }}` | A line that stands out. Tones: `warn`, `stop`, `info`. |
  | `{{ facts("Piano", plan_name, "Scade il", expiry_date) }}` | Label/value rows in a quiet panel. |
  | `{{ rows(items) }}` | The digest list, one stacked block per subscription. Caps at 60 entries and adds a "+N not shown" line; the built-in digest slices to 40 and says so in words, because Gmail clips a message past ~102KB and the totals at the bottom are the first thing to go. |

  Dates come out as the message's language writes them (`22-07-2026` in Italian).
  Plus the `|longdate` filter (`22 luglio 2026`) and two
  variables available everywhere: `site_url` (empty while the public URL is
  still the local default, so the button simply disappears) and `brand`.

  The accent colour follows the instance's colour theme, picked in Settings.
  Each block escapes its own arguments: the environment that renders admin
  templates has autoescape off, since the HTML parts need markup through.
  They produce HTML, so they are refused in the subject and Telegram parts,
  where they would render a table into a header or markup Telegram rejects.

A template an admin pastes that is already a complete document (it has an
`<html>` or `<body>`) is sent as-is, without the layout around it.

Getting those messages past spam filters is a DNS job, covered in
[EMAIL_DELIVERABILITY.md](EMAIL_DELIVERABILITY.md).

Messages to registered users also carry a one-click unsubscribe link; what it
needs from your setup is in the "One-click unsubscribe" section of the same
document.

## i18n

AccessFlow is available in Italian, English, French, German, Spanish and
European Portuguese. Pages use the language chosen in the top bar, or the
browser's. Emails, Telegram and push messages use the language set in each
person's profile; invite emails use `DEFAULT_LOCALE`.

Source strings are in English. Translations live in `app/translations/<locale>/LC_MESSAGES/messages.po`.
The built-in message texts are in `app/services/notification_templates.py`
(Italian, English), `notification_texts.py` (the others) and `push_texts.py`.
After changing templates/strings:

```bash
pybabel extract -F babel.cfg -o messages.pot .
pybabel update -i messages.pot -d app/translations
# edit the .po files, then:
pybabel compile -d app/translations
```

The Docker build compiles the catalogs automatically.


## Local development

```bash
python -m venv .venv
. .venv/bin/activate              # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt   # prod deps + pytest (prod uses requirements.txt)
export DATABASE_PATH=./data/app.db   # avoids the container's /data path
uvicorn app.main:app --reload
pytest
```

