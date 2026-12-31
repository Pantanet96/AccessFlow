# Changelog

All notable changes to AccessFlow are documented here.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [2.0.0] - 2027-01-01

> **Back up the database before updating**: this version changes it, and older versions don't start on it afterwards.

### Added

- API for automations, scripts and AI assistants (Settings > API, off by default): people, subscriptions, who has to pay, who to remove, invites, plans, libraries, reports, payments, activity log and jobs. It also does what the pages do: payments, plans, access, libraries, notes, labels, reminders, invites. Each program gets its own key, with a name and an optional expiry, shown once and revocable at any time. A key is read only unless you choose otherwise; removing people and sending broadcasts need a separate choice. A payment sent twice by a program is recorded once. See the [API page](docs/API.md).
- MCP server at `/api/v1/mcp`: AI assistants such as Claude can answer questions about your users and, if the key allows it, act for you.
- Activity log and user history: what was done through the API says with which key.
- Appreciation: a page that says, from 0 to 100, how much what is on the server is appreciated, in all and by library, with the trend over the last months. It also lists who hasn't been watching for a while, with their plan and whether they pay; nobody is written to or removed because of it. It needs Tautulli or Tracearr (Settings > Viewings): AccessFlow reads them once a day, never changes anything there, and keeps only the results and the date of each person's last viewing. See the [guide](docs/GUIDE.md#appreciation).
- Anyone can be left out of the appreciation from their page: an account used by a program, or a relative who rarely watches.
- User page: when they last watched something, if Tautulli or Tracearr is connected.
- Plans by the hour and on credit: people pay for what they watch. AccessFlow asks Plex once a minute what is playing and counts only the time a video is really playing, only for people on these plans, without storing what they watch. They are told when a fifth is left, at half an hour and at the end; then, as the plan says, every video is stopped with a message, or the libraries are taken away too. A credit plan has a price per hour, which can be different for one person. Trials can have hours too. Stopping a video needs Plex Pass. See the [guide](docs/GUIDE.md#hours-and-credit).
- Home page: admins and managers see who has finished the hours or credit, and whether they asked to renew.
- Plans: a limit of videos played at the same time. The newest one over it is stopped with a message (needs Plex Pass).
- Give time: days, hours or credit for free, to one person or to everybody picked in the users list, with a preview of the new dates, a reason and an optional message. Reports don't count it as income.

### Changed

- Payments: the list opens much faster with thousands of payments.
- Plans page: names are no longer cut in the list, and the form for a new plan is shorter.

### Fixed

- Users page: with long names the whole page was wider than the screen.
- Emails: in the dark theme the text of the button could hardly be read.

## [1.9.10] - 2026-12-24

### Changed

- Telegram messages for expired subscriptions say who to write to, by name, and how many days are left before access is suspended, like the emails.

## [1.9.9] - 2026-12-23

### Changed

- Clearer messages in all six languages. Expiry and end-of-trial messages say who to write to, by name: the user's manager or, without one, the superadmin. The reminder also gives the date in the first line, and the day before it says "tomorrow". Texts you customized in Settings stay as they are; the name is available there as `contact_name`.
- The welcome email's subject says that access to Plex is active, instead of welcoming people to the name of the plan.
- The last step of the invite says to come back to the email and press the button.

### Fixed

- "1 days left" and similar in the reminders.
- Trial messages on Telegram ran their lines together: each price is now on its own line.

## [1.9.8] - 2026-12-23

### Changed

- Amounts are written the way each language does, on the pages and in the messages: "5,00 €" instead of "5.00 €", except in English.

### Fixed

- Invites ignored the libraries of the chosen plan: the default ones were ticked, or all of them were shared if none was. Choosing a plan now ticks its libraries, and you can still change them. If they are the plan's, they also follow it when you change it later. For people already invited, the Libraries page shows who differs from their plan and puts them back with one click.

## [1.9.7] - 2026-12-23

### Fixed

- Deleting a user left them on the Plex server with their libraries, and nothing said so. The confirmation now asks whether to remove them from Plex too, and does it unless you untick it. If Plex does not respond nobody is deleted, so you can try again. People deleted before this version may still be on Plex: find them in Users with the status "Off", open them and choose Remove from Plex.

### Removed

- The `PLEX_REVOKE_ON_DELETE` variable: the choice is now made each time. If it is still in your configuration it is ignored.

## [1.9.6] - 2026-12-23

### Fixed

- Payments: confirming the same renewal from two windows at the same moment no longer extends the subscription twice.

## [1.9.5] - 2026-12-23

### Security

- The automatic description of the site's internal addresses (`/docs`, `/redoc`, `/openapi.json`) is no longer public. It listed the addresses to anyone who could reach the site; it showed no data and gave no access.

## [1.9.4] - 2026-12-23

### Changed

- Activity log: more compact. Entries are grouped by day, each line shows only the time, and the same action repeated in a row (sign-ins, for example) is one line with how many times and between which hours; open it to see every time. Nothing is removed from the log. Sent notifications are grouped by day too.

### Fixed

- Sent notifications: the reminder to remove someone from the server no longer says "lapsed trial" for people on a paid plan.
- Collect: people without a manager (the superadmin's own) are listed for admins and the superadmin too. Before, they appeared only on the home page.
- Collect and the weekly digest still listed people who are already in the list to remove from the server.
- Weekly collect digest: the superadmin now receives it, for the people without a manager. The switch in the profile was there and did nothing; turn it off there if you don't want the message.
- Expiry day: access always lasts through the whole expiry day (plus the grace days). With a date typed by hand it could end that same morning.
- Expiry day: the email and Telegram message say that the subscription expires today. Before, without grace days, they already said that access was suspended. A text you customized in Settings stays as you wrote it.
- Reactivating access or marking a renewal as paid while Plex does not respond: the page says so and the person stays listed as suspended, so you can try again. Before, they were shown as active without any library.
- The reminder to remove a lapsed trial from the server was sent again every 30 days or so. It is sent once.
- Notification retention of a few days: expiry reminders are no longer sent again once their entry has been cleaned up.
- A trial with no number of days, neither in the form nor on the plan, expired at once. It now lasts 7 days.
- Sign in with Plex, and connecting Plex in Settings: if Plex does not respond there is a message instead of an error page.
- Automatic jobs that start late (busy machine, container paused) run anyway instead of being skipped for that day.
- Reports: people who expire today no longer drop out of the upcoming expiries during the day.
- Dates typed by hand keep their day in every time zone, and a month added to a payment made just after midnight no longer starts from the day before. Impossible years are refused.
- Profile: a name made only of spaces and an invalid address are no longer logged as changes.

## [1.9.3] - 2026-12-23

> **Back up the database before updating** (Settings → System → Database backups, or copy `app.db` with the container stopped). This version changes the database at startup (migration `9f1a3b527da4`), and 1.9.2 or older does not start on an updated database. To go back, restore a backup made before the update: [how to](https://github.com/Pantanet96/AccessFlow/blob/main/docs/GUIDE.md#going-back-to-an-older-version). Anything recorded after that backup is lost.

### Added

- **Won't renew**, on the user page and in Collect: for someone who told you they are leaving. Access stays until the expiry date, reminders stop, and a renewal waiting for payment is cancelled. It can be undone at any time.
- Home page: one list, **To remove from the server**, with everyone to take off Plex: who won't renew (from the day after expiry), and trials and paid plans not renewed for 15 days. Admins can tick several people and remove them together; their page and history stay in AccessFlow.
- Plans: a paid plan can show its price in the messages sent when a trial ends (**Show its price in the end-of-trial messages**, off by default). Email and Telegram only: push notifications never contain prices.

### Changed

- Trials have their own messages before and after the end, instead of the ones about renewing a subscription. Both can be edited in Settings.
- Collect no longer lists people already removed from Plex, who said they won't renew, or who are in the list to remove from the server.

### Fixed

- Remove from Plex: if Plex does not respond, the page says so and nothing changes. Before, the user was marked as removed while still on the server.
- Plans page: no more sideways scrolling on phones.

## [1.9.2] - 2026-12-22

### Changed

- Profile: three tabs (Account, Notifications, Security) instead of one long page, in two columns on wide screens. Everything about Telegram is in one place, and each tab saves its own fields.

### Fixed

- Profile: connecting Telegram from the bot and then saving the page that was still open disconnected it again.
- Profile: a Telegram ID with letters was dropped without a word. The page now says so.

## [1.9.1] - 2026-12-22

> **Back up the database before updating** (Settings → System → Database backups, or copy `app.db` with the container stopped). This version changes the database at startup (migration `8e0f2a416c93`), and 1.9.0 or older does not start on an updated database. To go back, restore a backup made before the update: [how to](https://github.com/Pantanet96/AccessFlow/blob/main/docs/GUIDE.md#going-back-to-an-older-version). Anything recorded after that backup is lost.

### Added

- Broadcasts: a subject of your own, used for the email and as the title of the push notification. Left empty, it stays "Announcement" in each person's language.
- Broadcasts: the confirmation page shows the email as it will arrive.

## [1.9.0] - 2026-12-22

> **Back up the database before updating** (Settings → System → Database backups, or copy `app.db` with the container stopped). This version changes the database at startup (migrations `6c8d0e2f4a71` and `7d9e1f305b82`), and 1.8.15 or older does not start on an updated database. To go back, restore a backup made before the update: [how to](https://github.com/Pantanet96/AccessFlow/blob/main/docs/GUIDE.md#going-back-to-an-older-version). Anything recorded after that backup is lost.

### Added

- User page, History tab: payments, access changes and messages in date order, with a filter for each, and on top the customer's start date, total paid, last payment and last message. It covers what happened before the update too; messages go back as far as the notification retention.
- Notes on a user, seen only by whoever manages them.
- Labels on users ("colleagues", "gym"): from the user page or on several users at once, as a filter in the users list and as an audience for broadcasts. The people themselves never see them.
- "Friends and family?" next to users without a plan, on the home page, in the users list, on their page and as a bulk action. It asks first, then gives them the free plan with no expiry. Admins only. "Assign plan" beside it opens the plan form.
- A pencil next to the name on the user page goes to the field that changes it.
- Libraries page, for admins: a table of people and Plex libraries. Give or take a library for one person or for everybody listed, see who differs from their plan and go back to the plan with one click.
- Temporary access to a library: on the user page, Access tab, give one or more extra libraries up to a day. They are taken away on their own, the normal libraries are never touched, and the person is told 3 days before and, if you tick the box, when you give them (email, Telegram, push; the text can be changed in Settings).
- The Plex username next to the name in the lists of users without a plan.

### Changed

- Moderators see the history of their own users. Until now "Recent activity" was for admins only.
- Suspensions made by the daily check appear in the activity log.
- The activity log says which libraries were given and which were taken away.

### Fixed

- On the user page, someone who has all the libraries because nobody ever chose them was shown with none.
- Saving a user's libraries with none ticked gave them all of them, because Plex reads an empty list as "everything". It is now refused: to take them all away, suspend the access.

## [1.8.15] - 2026-12-22

### Added

- Your own name and logo, in Settings → Appearance. They replace AccessFlow on the sign-in page, in the menu, in the browser tab, on the icon of the installed app, in emails, push notifications and the bot's replies. The logo is saved in the database, so backups include it. Phones that already have the app installed may show the new icon only after installing it again.

### Fixed

- Broadcast emails went out as bare text. They now have the same look as every other email, with the theme's colours, the footer and the unsubscribe link; web addresses in the message are links.

## [1.8.14] - 2026-12-22

### Added

- Neon theme: black, white, cyan and magenta, square corners. Settings → Appearance.

### Changed

- Settings: a menu on the left with one section at a time, using the whole width of the screen. On the phone the menu is a list at the top. Old links keep working.
- Plain background instead of the photo, on every page and in every theme.
- Buttons that delete or remove something are a clear red in every theme.

### Fixed

- Changing language right after a test or a rejected save showed `Method Not Allowed`. The language menu now also keeps the open section and the filters.
- User page: the renewal and expiry buttons line up with their fields.
- Date fields: the calendar icon was black on a dark background in Chrome.
- Plans: the type "Paid" is "A pagamento" in Italian, not "Pagato", and has its own wording in the other languages too.

## [1.8.13] - 2026-12-22

### Fixed

- Dates are written the way each language does (22-07-2026 in Italian, 22/07/2026 in French, Spanish and Portuguese, 22.07.2026 in German) on every page and in every message, including templates you have customized. Before, most of them were 2026-07-22 in every language. English keeps 2026-07-22, and so does the CSV export, which spreadsheets read as a date.

## [1.8.12] - 2026-12-22

### Added

- AccessFlow in French, German, Spanish and European Portuguese, next to Italian and English: the pages, the built-in emails and Telegram messages, push notifications and the bot's replies. Pages follow the browser's language or the menu at the top; messages follow the language each person sets in their profile. The translations have not been reviewed by native speakers yet: corrections are welcome.

### Changed

- Settings → Notification templates shows one language at a time.
- The Telegram bot answers in the user's language instead of always in English.

### Fixed

- Telegram welcome and renewal request messages: the lines after the first one were stuck together. A template you have customized keeps your text; to get the fix there, write `+%}` instead of `%}` where a new line follows.

## [1.8.11] - 2026-12-22

### Added

- Restore a backup from the app, without stopping the container: Settings → System → Database backups, from the list or from a file you downloaded. Superadmin only, with the password. The file is checked and updated on a copy first; then the current database is saved, the site stops for a few seconds and the backup takes its place. If anything goes wrong, the previous database comes back.

## [1.8.10] - 2026-12-22

> **Back up the database before updating** (Settings → System → Database backups, or copy `app.db` with the container stopped). This version changes the database at startup (migration `5b7c9d1e3f60`), and 1.8.9 or older does not start on an updated database. To go back, restore a backup made before the update: [how to](https://github.com/Pantanet96/AccessFlow/blob/main/docs/GUIDE.md#going-back-to-an-older-version). Anything recorded after that backup is lost.

### Added

- Push notifications as a third channel next to email and Telegram, for everybody, with no other app or account to set up. Each person turns them on in Profile → Notifications on this device, on every device they want. They cover expiry reminders, confirmed payments, broadcasts, renewal requests, the collection digest and expired trials. They never show amounts or notes. See [the guide](https://github.com/Pantanet96/AccessFlow/blob/main/docs/GUIDE.md#push-notifications) for what they need: an https address, and on iPhone the installed app.
- Superadmins with push on are told when a background job fails, at most once a day per job.

### Changed

- New dependency `http_ece` (encryption of push messages) and new table `push_device`.

## [1.8.9] - 2026-12-22

### Added

- Users list: the Select button turns on selection. Tick users (or all those matching the filters, across pages) and send a reminder or change the manager for all of them at once. A confirmation says how many are affected; users with no expiry date or no linked channel are skipped by reminders. Moderators can send reminders to their own users.
- Audit log: the activity can be filtered by person (what they did and what was done to them), action and dates. Older entries are now reachable page by page; before, only the last 300 were shown.

### Fixed

- Audit log: four actions (expiry date, currency, local sign-in visibility, libraries re-applied) were shown with their internal name.

## [1.8.8] - 2026-12-22

> **Back up the database before updating** (Settings → System → Database backups, or copy `app.db` with the container stopped). This version changes the database at startup (migration `b0c1d2e3f4a5`), and 1.8.7 or older does not start on an updated database. To go back, restore a backup made before the update: [how to](https://github.com/Pantanet96/AccessFlow/blob/main/docs/GUIDE.md#going-back-to-an-older-version). Anything recorded after that backup is lost.

### Added

- Broadcast: before sending, a confirmation page shows the message, how many people get it by email, by Telegram or only in the app, and their names. Nothing goes out until you confirm.
- Broadcast: recipients can be narrowed by status, plan, manager and role, combined as you like. The notice inside the app is shown only to them.
- After sending, the page says how many messages went out and how many failed, with a link to see which.

### Changed

- A double click or a page reload no longer sends the same broadcast twice.
- Broadcasts are limited to 4000 characters: Telegram refuses longer messages.
- The database gets two new columns on `broadcast` (migration `b0c1d2e3f4a5`), added at startup.

## [1.8.7] - 2026-12-22

### Added

- Settings → System → Database backups: the list of backups with date and size, a Download button and "Back up now". Superadmin only; each download is written to the audit log. Keep a copy elsewhere: backups sit on the same disk as the database.
- Guide: how to restore a backup, step by step.

## [1.8.6] - 2026-12-22

### Added

- When a user asks to renew, their manager gets an email/Telegram message right away with plan, amount and payment note. If the user has no active manager, the admins get it. At most one alert a day per subscription, even if the user cancels and asks again.
- When a payment is marked as paid, the user gets a confirmation with the new expiry date.
- Both messages follow each person's notification channels, can be edited in Settings → Notification templates and appear in the sent notifications.

## [1.8.5] - 2026-12-22

### Added

- Settings → Jobs shows how the last run of each background job went (succeeded, with problems, failed, skipped), when, and why. It also reports what used to fail quietly inside a run: a suspension Plex refused, libraries or invites it couldn't update, messages not sent, Overseerr not responding.
- Home page: the superadmin sees an alert when the last run of a job failed or had problems. It goes away once the job runs cleanly.

### Fixed

- The daily library sync no longer tries to invite the owner of the Plex server, which Plex refused with an error in the log every day. The same goes for reactivating the owner's access or changing their libraries (#17).
- "Run now" on a job that fails no longer shows an error page.
- Phone: the Settings tabs no longer run off the screen; they wrap onto a second line.

## [1.8.4] - 2026-12-22

### Added

- Users list: click a column header (User, Status, Plan, Expiry, Manager) to sort; click again to reverse. Every column reverses completely: users with no plan, expiry or manager come last going up and first going down. The last order is remembered on the device.
- Users list: the Filters button opens a side panel (a bottom sheet on the phone) with every filter and the sort order. Each group accepts several values at once, shows how many users each option would match and updates the list as you tick. On the phone, drag the sheet down to close it. Active filters stay as removable chips under the search box, which is always visible.

### Changed

- Desktop: the side menu collapses to a narrow rail of icons with the button at its top or Ctrl+B (⌘B on Mac); the name of each section shows on hover. The choice is remembered on the device, and on smaller screens the menu starts collapsed.
- Desktop: menu sections are grouped (Management, Activity, System). Profile and Sign out moved to an account menu at the top right, and the app name is no longer shown twice. The phone keeps its bottom bar.

## [1.8.3] - 2026-12-07

### Added

- "Install the app" in the profile: an Install button where the browser supports it (Chrome, Edge, Android), the steps to follow on iPhone/iPad, or a "you're using the installed app" note.
- A small banner on the home page offers the same install. It only shows where the app can actually be installed and isn't already, and once closed with ✕ it never comes back on that device. It replaces Chrome's own install bar.

## [1.8.2] - 2026-12-07

### Added

- The site can be installed as an app: on a phone it gets its own icon on the home screen and opens full screen, without the browser bars; on a computer Chrome and Edge offer "Install". On Android/Chrome use the menu → "Install app" (or "Add to Home screen"); on iPhone/iPad open it in Safari → Share → "Add to Home Screen". It needs the site to be reached over HTTPS. The app bar takes the colour theme picked in Settings. It works online only: no offline mode and no push notifications.

## [1.8.1] - 2026-12-07

### Fixed

- An expired trial can now be renewed from the user page ("Renew trial"). Switching to a paid plan opens a pending renewal, like a normal renewal: marking it paid starts the paid time from today and restores access. Before, the only way was "Change plan", which skipped the payment step and never restored access. Admins can also extend a trial by 1 to 30 days, counted from today if it has already expired; access is restored.

### Added

- 15 days after a trial expires without being renewed, the user's manager and the admins get one email/Telegram reminder to remove the user from the Plex server. Their libraries are already hidden at expiry, but they stay on the server until removed. The message can be edited in Settings → Notification templates.
- Lapsed trials still on the server are listed in the home page to-do list until someone removes them from Plex.

### Changed

- The app now records when a user was removed from Plex (migration `a9b0c1d2e3f4`, filled in from the activity log for users already removed). "Reactivate access" clears it.
- Dependencies updated: fastapi 0.165.0, uvicorn 0.55.0, sqlmodel 0.0.50, passlib 1.9.5, python-multipart 0.0.34, httpx 0.29.0.

## [1.8.0] - 2026-11-30

### Added

- Users page redesign: summary tiles (all users, active, expiring within 7 days, expired or suspended) that double as quick filters, an All / Clients / Staff switch, a Filters panel with removable chips for the active filters, initials avatars with a status dot, a status pill, a days-left bar and email/Telegram channel icons. Row actions (open, delete) sit in a "⋯" menu. On a phone the list uses matching cards.
- User page redesign: a header with status and the main actions (send reminder, suspend or reactivate, renew), a stats row, and Overview / Subscription / Access tabs. The tab you were on is kept after saving a form.
- Admins see a user's recent activity on their page: plan, access and manager changes, reminders, renewals, payments and email unsubscribes.

### Changed

- Name, role and manager are edited from the user page only; the users list no longer has inline editors.

## [1.7.0] - 2026-11-30

### Added

- Sent notifications: each row has a "View content" button that opens the message in a popup (email with its subject and layout, Telegram as a chat bubble, broadcast text). The content is regenerated on demand with the current templates, never stored. Unsubscribe and Telegram-binding links are disabled in the preview. Moderators can open only their own users' notifications.

### Changed

- Broadcast log rows now record which broadcast they belong to (migration `e5f6a7b8c9d0`).

## [1.6.1] - 2026-11-16

### Changed

- Dependencies updated: fastapi 0.162.5, sqlmodel 0.0.49, pydantic-settings 2.16.3, python-dateutil 4.0.0, python-multipart 0.0.33, cryptography 50.0.2, alembic 1.20.1, uvloop 0.23.0, httptools 0.9.0.

## [1.6.0] - 2026-11-14

### Added

- Notification emails have a new layout: readable on a phone, dark mode, and the accent colour of the instance theme. Templates can use four building blocks (`button`, `notice`, `facts`, `rows`); the plain-text part is derived from the HTML.
- One-click unsubscribe: emails carry `List-Unsubscribe` headers and a footer link that turns off email notifications for that user. It needs a public `PUBLIC_BASE_URL`; the mailbox provider's own button also needs https.
- The users list flags who has email notifications turned off.
- Reply-To address for notifications (Settings, or `SMTP_REPLY_TO`).
- `SMTP_SEND_DELAY`: optional pause between messages of the same run, for relays that throttle bursts.
- Settings warn when the From address is missing or on a freemail domain your relay can't sign for.
- `docs/EMAIL_DELIVERABILITY.md`: SPF, DKIM and DMARC setup.

### Changed

- Emails carry `Date`, a `Message-ID` on the From domain and `Auto-Submitted`, and an expiry scan, a digest run or a broadcast uses one SMTP connection instead of one per message.
- The default email texts are rewritten. Templates you customised are kept as they are.
- Digests list at most 40 rows by email and 25 on Telegram, then a count of the rest.

## [1.5.5] - 2026-10-27

### Security

- On https, session and sign-in cookies use the `__Host-` prefix, so another subdomain can't plant them. Everyone signs in again once after updating.
- Saving an https public URL from a page opened over plain http is refused, since it would sign the admin out for good.
- Form submissions carrying neither an `Origin` nor a `Sec-Fetch-Site` header are refused.
- Suspend, reactivate and grace check the role up front; dismissing a banner can't hide future ones.
- `ALLOW_INSECURE_SECRET` with an https `PUBLIC_BASE_URL` logs a warning at startup.

### Fixed

- The app starts again with `ALLOW_INSECURE_SECRET` and an https `PUBLIC_BASE_URL`, as before 1.5.4.

## [1.5.4] - 2026-10-27 [YANKED]

Withdrawn: it refused to start with `ALLOW_INSECURE_SECRET` and an https `PUBLIC_BASE_URL`. Use 1.5.5.

## [1.5.3] - 2026-10-07

### Fixed

- Local login no longer fails with "CSRF check failed" when the app is reached over plain http (e.g. a LAN IP).

## [1.5.2] - 2026-10-07

### Changed

- Dependencies updated: sqlmodel 0.0.47, uvicorn 0.54.0, plexapi 4.18.3.

## [1.5.1] - 2026-09-24

### Security

- Two-step verification now applies to Plex sign-in too, not only to the password login.

## [1.5.0] - 2026-09-24

### Security

- Repeated failed logins from the same IP lock it for longer each time: 5, 10, 15, 30, 60, 120, then 240 minutes; the count starts over after a day without failures.
- New local passwords need at least 12 characters, must not contain the username or be a common password, and are capped at bcrypt's 72 bytes.
- The superadmin sees a warning while their password does not meet the rules, or while INITIAL_SUPERADMIN_PASSWORD.txt is still on the server.
- Optional two-step verification (TOTP authenticator app) for local login, with 10 one-time recovery codes; `SUPERADMIN_MFA_RESET=true` turns it off if the phone is lost.

## [1.4.1] - 2026-09-24

### Changed

- Dependencies updated: uvicorn 0.53.0, alembic 1.20.0, python-telegram-bot 21.11.1.

## [1.4.0] - 2026-09-24

### Added

- Invites expire after 30 days (date stated in the invite email); the daily scan withdraws the Plex share of expired ones.
- Pending invites on the home page with days left and a "+30 days" button, also for a manager's own users.
- Invite history (accepted, expired) on the invites page.

### Fixed

- Dates, times and report months follow the app's timezone instead of UTC; a payment just after midnight on the 1st was counted in the previous month.

### Security

- Plex sign-in no longer matches a user already linked to a different Plex account by email alone; a reused email could take over that user, or the superadmin.
- Plex sign-in is rate limited per IP; a flood of anonymous requests could tie up the app waiting on plex.tv.

## [1.3.4] - 2026-09-23

### Fixed

- Changing a user's plan drops the open renewal of the old plan, which could bill the old price or put an expiry on an unlimited plan.
- Deleting a plan no longer fails with an error when invites reference it; a plan still used by a pending invite is shown as in use.
- A paid plan now requires a duration; without one, subscriptions expired at once and renewals added no time.
- A Telegram ID already linked to another account can no longer be set from the profile or imported from Overseerr.
- A new Telegram bot token takes effect right away instead of after a restart.
- The Telegram test no longer says the test message was sent when it was not.
- Deleting a user now ends their open sessions for good, even if the account is later restored.
- SMTP on port 465 (implicit TLS) now works.
- A failed backup no longer leaves a partial file that pushes a good backup out of retention.
- Reconnecting Plex forgets the previously selected server, so shares no longer target a server of the old login.
- An out-of-range report month or a malformed manager choice no longer returns a server error.
- Dismissing the banner or the tutorial no longer fails on pages shown after a form submission.

## [1.3.3] - 2026-09-23

### Fixed

- Confirmation dialogs no longer break (and get skipped) when their text contains an apostrophe.
- "Run now" no longer overlaps a job that is already running, which could send reminders twice and abort the scan.
- A reminder missed because sending failed or the app was down is sent on the next run (up to 7 days late) instead of being lost.
- Reminder days and the manager digest weekday follow the app timezone instead of UTC, so early-morning runs no longer land one day off.

## [1.3.2] - 2026-09-23

### Fixed

- Suspending a user now actually removes their Plex library share.
- Default Telegram expiry reminder and welcome messages are no longer rejected by Telegram.
- Users removed from Plex are no longer re-invited by the next daily library sync.
- Key rotation now requires a 32-character secret, the same minimum the app enforces at startup.
- Deleting a user now cancels their subscription and pending renewals, so they stop getting reminders and counting in reports.
- During the grace period users keep their plan's libraries and Overseerr rights instead of getting the global defaults.
- Invites on a paid plan now record the first payment in reports instead of leaving a pending renewal to collect again.
- Sharing no longer falls back to all libraries when every configured library was renamed or deleted on Plex.
- A suspension that fails on Plex is retried by the next daily run instead of being marked done; manual suspend shows the error.
- Creating a renewal twice (e.g. double click) no longer produces two pending renewals.
- Reports: the renewal rate counts paid renewals (it read ~0%), and "already collected" is a share of the month total (it could exceed 100%).
- Users list: sorting now applies across pages, not only within the current one.
- A manager with assigned users can no longer be demoted to user (same rule as delete); reassign them first.
- CSV export: cells starting with a formula character are escaped so spreadsheets show them as text.
- Notification templates are validated against the variables of their own type, so a template that would fail when sent is rejected on save.
- An invalid SMTP port is rejected on save and no longer breaks the Settings page.
- Overdue subscriptions stay visible and renewable instead of showing "No active subscription"; assigning a plan to an overdue user no longer creates a second subscription.

## [1.3.1] - 2026-09-10

### Fixed

- The expiry-scan job (reminder emails + manager weekly digest) now runs at a fixed hour of day instead of drifting with app restarts like the 1.3.0 interval-based jobs. Configurable from Settings > Jobs.

## [1.3.0] - 2026-09-10

### Added

- Pending invites now auto-activate once the invitee accepts the Plex share, no more getting stuck in "pending" forever. A "Check now" button on Invites triggers the check on demand.
- New Settings > Jobs page: every background job's run interval is configurable in hours, with a live next-run countdown and a manual "Run now" per job.

### Changed

- Background jobs (expiry scan, Plex reconciliation, database backup) now run on a configurable interval instead of a fixed time of day.

## [1.2.5] - 2026-09-02

### Security

- Closed an open redirect in the tutorial and broadcast dismiss actions.
- Made the notification-email check immune to a slow-regex denial of service.

## [1.2.4] - 2026-09-01

### Fixed

- The invite role dropdown now starts at `user` instead of `admin`, so nobody is invited as an administrator by accident.

## [1.2.3] - 2026-09-01

### Security

- Bumped `postcss` and `nanoid` (build-time only) past two high-severity advisories.
- Bumped `pytest` to 9.1.1, which fixes CVE-2025-71176 in its tmp_path handling.
- Dropped the unused `aiosmtplib` from local environments, where two of its CVEs still applied.

### Changed

- The asset stage now builds on Node 22 (Node 20 stopped getting security patches) and installs from the lockfile with `npm ci`, so the image no longer resolves a different transitive tree on every build.
- Bumped `cryptography`, `alembic`, `uvicorn`, `sqlmodel` and `pydantic-settings` to their current patch releases.

## [1.2.2] - 2026-09-01

### Fixed

- Withdrawing an invite now really removes it from plex.tv when the invitee has no Plex account yet.
- Re-inviting recovers from an invite plex.tv still holds open, instead of failing with "already sharing".

## [1.2.1] - 2026-09-01

### Fixed

- **Withdrawing an invite left it pending on plex.tv** whenever the invitee had
  not created a Plex account yet -- the common case, since the invite mail is
  what tells them to. plexapi's `pendingInvite()` only matches an invite whose
  `username` is set, and plex.tv leaves that empty until the address has an
  account, so `cancelInvite(email)` raised `NotFound`. The withdrawal swallowed
  it, cleared the `shared_servers` row and reported success, while the friend
  invite stayed pending. The invite is now looked up by email and cancelled by
  object, which skips plexapi's own lookup.

## [1.2.0] - 2026-09-01

### Added

- **Invite email.** Inviting someone now emails them as well as sharing the
  server on Plex, spelling out both ways in: accept the share and sign in
  (existing Plex account), or create a free Plex account with the invited
  address first (the common case for a new user). The copy warns that signing
  up under a different address breaks activation, since first sign-in matches
  the invite by email. It is a `invite` notification template like every other
  message — editable per language from Settings → Notification templates — and
  email-only, because an invitee has no Telegram link until after first sign-in.
- **"Resend email" on a pending invite**, for a message that bounced or landed
  in spam. It re-sends only the email; the Plex share is left alone.
- **The public address is configurable** in Settings → System, instead of being
  reachable only through the `PUBLIC_BASE_URL` env var. Plex sign-in and the
  invite link are built from it, so a deploy behind a reverse proxy needs it
  right; the page warns when it is still pointing at localhost. A blank value
  falls back to the env var, and cookies stay `Secure` when either says https,
  so a typo can't downgrade a working HTTPS deploy.
- **Invite emails appear in the notification history** with their send status,
  like every other message. `notification_log.user_id` is now nullable and
  carries `invite_id` instead — the invitee has no user account yet.

### Fixed

- **The audit log and the notification history now render in Italian.** Their
  labels are stored in a dict and translated at render (`_(LABELS[key])`), and
  `pybabel extract` only sees string literals sitting inside a gettext call — so
  56 of them never reached the catalog and fell back to English regardless of
  the chosen language. The same held for the subscription and renewal statuses
  templates translate as `_(value|capitalize)`. Marking each literal with the
  new `N_()` at its definition puts them in `messages.pot`; a test now fails if
  any of them goes missing from the Italian catalog again.
- **Re-inviting an address whose invite was withdrawn no longer dead-ends.** A
  share lives in two places on plex.tv — the friend invite and the server's
  `shared_servers` row — and withdrawing an invite only removed the first, with
  any failure swallowed silently. The local invite disappeared while plex.tv
  still held the share, so the next invite for that address came back
  `400 You're already sharing this server with <email>`. Withdrawing now sweeps
  the share list too, and inviting recovers from that 400 by editing the
  existing share (or dropping the stale row and inviting again).
- **A Plex withdrawal that fails is now reported.** The invite is still removed
  locally, but the page says Plex did not confirm it and the reason is recorded
  in the audit log, instead of the two sides drifting apart in silence.
- **List items no longer run together in the plain-text part of an email.** The
  HTML-to-text fallback only translated `<br>` and `</p>`, so stripping the tags
  glued every `<li>` to the next one. It shows worst on the new invite mail,
  whose numbered steps are the instructions the invitee has to follow, and it
  had been affecting the manager digest's per-user rows all along.

## [1.1.0] - 2026-08-28

### Added

- [Unraid Community Applications](unraid/accessflow.xml) template, plus the
  `ca_profile.xml` needed to submit the app to the CA repository.
- MIT [LICENSE](LICENSE).

### Changed

- **Users table: 10 columns down to 8, no more horizontal scrolling.** On a
  1920px display the table overflowed its container and the Actions buttons sat
  off-screen. Username now sits under the real name (the pairing the mobile card
  already used), and Expiry merged into Subscription — an expired subscription
  and an expired date were two columns saying the same thing.
- **Action buttons are icon-only.** The "Subscription" and "Delete" labels cost
  roughly 180px of table width on every row. `title` and `aria-label` are kept,
  so screen readers and tooltips still name them.
- **Real name column widened to 14rem** and the inline rename input no longer
  carries its own `min-width`, which was clipping longer names mid-word.
- **Click anywhere on a row to open that user's subscription.** Clicks on form
  controls (inline rename, role and manager selects, the action buttons) and
  text selection are excluded. The subscription icon button stays in the Actions
  cell: a `<tr>` is not focusable, so it remains the keyboard path.
- **Subscription and Access columns are centered**, with the date stacked over
  its badge instead of sitting beside it — the column only has to be as wide as
  the wider of the two.
- **Page max width raised from 1440px to 1760px**, so a 27" 1080p display uses
  the room it has once the 256px sidebar is subtracted.
- **Mobile card shows the Plex username** next to the role on the same line, so
  the card keeps its height. Accounts without a Plex handle (local logins) show
  just the role rather than a placeholder dash.
- Table cell padding tightened from `px-4` to `px-3`.

### Fixed

- **Plex and Tautulli showed "Linux" and the container hostname instead of
  "AccessFlow".** plexapi defaults its identifying headers to `uname()`, so every
  admin call made through `plex_service.py` reported the container rather than
  the app. The `PLEXAPI_HEADER_*` variables are now set at the image level, which
  covers `MyPlexAccount` and `PlexServer` too — not only the manual httpx calls
  in `plex_oauth.py`, which were already correct.
- **Elements with the `hidden` attribute stayed visible when they also carried a
  display utility class.** Tailwind's preflight `[hidden]{display:none}` and
  `.flex{display:flex}` have equal specificity, so `.flex` won on source order —
  the users list showed "No users match your filters" while listing users. Now
  `[hidden]` is `!important`, as the HTML spec's own suggested rendering has it.
  This applies app-wide, not just to the users list.
- **The footer was hidden underneath the fixed mobile navigation bar.** The
  clearance padding was on `<main>`, but the footer is its sibling, not its
  child; the padding now sits on the element that contains both.

### Removed

- The `responsive` class and `data-label` attributes on the users table. That
  table is `hidden md:block` and the mobile viewport gets the card list instead,
  so the stacked-card CSS could never fire. The CSS itself stays — Plans,
  Reports, Requests, Invites, Index and Subscriptions still use it.

## [1.0.1]

### Added

- OCI image labels (`title`, `description`, `source`) on the Docker image, so
  registries and tooling can identify and link back to the project.
- README screenshots, including the selectable color themes.

### Changed

- The application version reported in the footer is now kept in sync with the
  release tag.

## [1.0.0]

First public release. Self-hosted Plex access and subscription manager:
user and library management, subscription plans with expiry and renewals,
payment collection, email and Telegram notifications, invites, broadcasts,
reports and an audit log.

[1.2.4]: https://github.com/Pantanet96/AccessFlow/releases/tag/v1.2.4
[1.2.3]: https://github.com/Pantanet96/AccessFlow/releases/tag/v1.2.3
[1.2.2]: https://github.com/Pantanet96/AccessFlow/releases/tag/v1.2.2
[1.2.1]: https://github.com/Pantanet96/AccessFlow/releases/tag/v1.2.1
[1.2.0]: https://github.com/Pantanet96/AccessFlow/releases/tag/v1.2.0
[1.1.0]: https://github.com/Pantanet96/AccessFlow/releases/tag/v1.1.0
[1.0.1]: https://github.com/Pantanet96/AccessFlow/releases/tag/v1.0.1
[1.0.0]: https://github.com/Pantanet96/AccessFlow/releases/tag/v1.0.0
