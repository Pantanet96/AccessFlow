# API

Lets other programs use AccessFlow: Home Assistant, n8n, scripts, AI assistants.
It is **off by default**, and each key can do only what you choose.

## Turn it on

1. Settings → API → **Turn on the API**.
2. **New key**: a name (one key for each program), what it can do, how long it lasts, your password.
3. Copy the key. It is shown once: only a fingerprint is stored.

```bash
curl -H "Authorization: Bearer af_ro_..." https://accessflow.example.com/api/v1/overview
```

Tools that can't send `Authorization` can use the header `X-API-Key`. A key in the address
(`?api_key=`) is not accepted: addresses end up in logs.

## What a key can do

| Kind | Can do |
|---|---|
| **Read only** (`af_ro_…`) | Read everything a superadmin sees: names, email addresses, payments, notes, activity log |
| **Read and write** (`af_rw_…`) | Also payments, plans, expiry dates, access, libraries, notes, labels, reminders, invites |
| **Everything** (`af_rw_…`) | Also what can't be undone: remove from Plex, remove from AccessFlow, broadcasts |

Give each program the least it needs. No key touches passwords, settings, backups, roles, other
keys or a superadmin's account, and passwords, tokens and invite links never come out.

What a key does is in the activity log, in the name of who made the key and with the key's name.

A key works as long as the superadmin who made it is active. Revoke it from the same page: it
stops at once.

## Conventions

- Moments (`..._at`) are UTC (`2026-12-23T10:00:00Z`). Days (`..._on`, `from`, `to`) are calendar
  days in the server's time zone, which `/me` tells.
- Amounts are in cents; `currency` is next to them.
- `limit` (50, at most 200) and `offset` move through a list; `total` counts it all. The activity
  log uses `before_id` instead.
- Errors are always `{"error": {"code": "...", "message": "..."}}`.

| Status | `code` | Meaning |
|---|---|---|
| 401 | `missing_key`, `invalid_key` | No key; or unknown, revoked, expired |
| 403 | `api_disabled` | The API is off in Settings |
| 403 | `read_only_key`, `not_allowed` | This key may not do it, or nobody may from here |
| 404 | `not_found` | No such address or item |
| 409 | `not_possible`, `no_subscription`, `renewal_pending`, `already_paid`, `amount_mismatch`, `already_invited`, `already_a_user`, `recipients_changed`, `already_sent` | Things are not as the request expects, the message says why |
| 409 | `busy` | Another change to the same person is running: try again after `Retry-After` |
| 409 | `outcome_unknown` | See [Repeating a request](#repeating-a-request) |
| 413 | `too_large` | Over 100,000 bytes |
| 422 | `invalid_request` | A parameter is wrong, the message says which |
| 422 | `idempotency_key_required`, `idempotency_key_reused` | See [Repeating a request](#repeating-a-request) |
| 429 | `rate_limited` | Over 120 requests a minute with one key |
| 429 | `too_many_attempts` | Five wrong keys from one address: it waits longer each time. Good keys from there keep working |
| 502, 503 | `plex_unavailable`, `plex_refused` | Plex does not respond, or said no |
| 503 | `maintenance` | A backup is being restored |

On 429, `busy` and `maintenance` wait the seconds given in `Retry-After`. An error on a change means
that nothing was done, except `outcome_unknown` and 500.

## Repeating a request

A program that gets no answer doesn't know whether the payment was recorded. So every change takes
the header `Idempotency-Key`, a value of yours (up to 200 characters) such as the transaction id
(`payments` and `gift` refuse to work without it):

```bash
curl -X POST -H "Authorization: Bearer af_rw_..." -H "Idempotency-Key: 1AB23456" \
  -H "Content-Type: application/json" \
  -d '{"reference": "PayPal 1AB23456", "amount_cents": 500}' \
  https://accessflow.example.com/api/v1/users/6/payments
```

- Sent again, even with another key, it gives the first answer back (with the header
  `Idempotent-Replay: true`) and does nothing. It is remembered for 30 days.
- A different payment needs a different value, even with the same amount on the same day.
- After an error that did nothing, the same value can be used again.
- With a different request it is refused (`idempotency_key_reused`).
- `outcome_unknown`: the first request is still running, or was cut off by a restart. Look at the
  person before sending it with a new value.

Payments and broadcasts require it.

## Reading

All `GET`, under `/api/v1`. The full description, for tools that import OpenAPI, is at
`/api/v1/openapi.json` (with a key).

| Address | What | Parameters |
|---|---|---|
| `/me` | The key in use, version, time zone, currency | |
| `/overview` | Where things stand, in one call | |
| `/users` | People | `q`, `state` (repeatable), `role`, `label`, `plan_id`, `manager_id` (0 = none), `expires_within`, `idle_days`, `limit`, `offset` |
| `/users/{id}` | One person, with libraries, notes, renewals and which messages reach them | |
| `/collect` | Who has to pay, most overdue first | `days`, `limit`, `offset` |
| `/renewals/pending` | Renewals waiting for their payment | `limit`, `offset` |
| `/removals` | Subscription over, still member of the Plex server. `access_suspended` = already without libraries | |
| `/invites` | Invites not accepted yet | |
| `/plans` | Plans, retired ones included | |
| `/libraries` | Libraries on the Plex server | |
| `/appreciation` | How much the contents are appreciated, 0-100, in all and by library, with the history. Needs Tautulli or Tracearr | |
| `/reports/summary` | One month of money | `month` (`YYYY-MM`) |
| `/reports/monthly` | Collected month by month | `months` (12, at most 60) |
| `/payments` | Payments recorded | `from`, `to` (`YYYY-MM-DD`), `limit`, `offset` |
| `/audit` | Activity log | `user_id`, `action`, `from`, `to`, `before_id`, `limit` |
| `/jobs` | Automatic jobs | |

`state` is one of `active`, `soon` (expires within 7 days), `expired`, `suspended` (access off),
`off` (removed from AccessFlow), `none` (no subscription), `staff`.

## Changing

The body is JSON; a field that doesn't exist is refused. Answers give the person as they are
afterwards, like `GET /users/{id}`.

| Address | What | Body (`?` = optional) |
|---|---|---|
| `POST /users/{id}/payments` | Record a payment: pays the waiting renewal, or makes one and pays it. Gives access back and tells the person | `reference`, `amount_cents?`, `periods?`, `paid_on?` |
| `POST /users/{id}/renewals` | Open a renewal to be paid later | `periods?` |
| `POST /renewals/{id}/pay` | That renewal was paid | `reference`, `amount_cents?`, `paid_on?` |
| `DELETE /renewals/{id}` | Delete a renewal not paid yet | |
| `PUT /users/{id}/plan` | Give or change the plan | `plan_id`, `trial_days?`, `paid_from?`, `periods?` |
| `PUT /users/{id}/expiry` | Correct the expiry date | `expires_on` |
| `PUT /users/{id}/wont-renew` | They won't renew, or changed their mind | `wont_renew` |
| `POST /users/{id}/gift` | Days, hours or credit for free, added to what they have; from today if it had finished, and then access comes back. Not a payment | `days?`, `hours?`, `credit_cents?`, `reason?`, `notify?` |
| `PUT /users/{id}/left` | Correct the hours or credit left: the whole amount. Records no payment | `minutes` or `credit_cents` |
| `PUT /users/{id}/price-per-hour` | Their own price per hour on a credit plan; `null` = the plan's | `price_per_hour_cents` |
| `POST /users/{id}/trial/extend` | More days of trial, and hours if it counts them | `days`, `hours?` |
| `POST /users/{id}/reminder` | Send the expiry reminder now | |
| `POST /users/{id}/suspend`, `/reactivate` | Take the libraries away, give them back | |
| `PUT /users/{id}/libraries` | The whole list of their libraries | `libraries` |
| `POST /users/{id}/temporary-libraries` | More libraries up to a day | `libraries`, `until`, `notify?` |
| `DELETE /users/{id}/temporary-libraries/{id}` | End one now | |
| `POST /users/{id}/notes` | Add a note | `text` |
| `DELETE /users/{id}/notes/{id}` | Delete it | |
| `POST /users/{id}/labels` | Add a label | `label` |
| `DELETE /users/{id}/labels?label=…` | Take it off | |
| `POST /invites` | Invite somebody, always as a plain user | `email`, `name`, `plan_id?`, `trial_days?`, `libraries?`, `manager_id?` |
| `POST /invites/{id}/extend`, `/resend` | 30 more days; send the email again | |
| `DELETE /invites/{id}` | Withdraw it | |

On a plan by the hour or on credit, `minutes_left` and `credit_left_cents` say what is left (null on
the other plans), and a payment adds to it.

With `amount_cents` a payment is recorded only if it is exactly what is due. Send it when the amount
comes from a payment service.

Only with a key that can do **everything**:

| Address | What | Body |
|---|---|---|
| `POST /users/{id}/remove-from-plex` | Off the Plex server. Their Overseerr account goes too, with its requests | |
| `DELETE /users/{id}` | Remove from AccessFlow. Payments and notes stay, with the state `off`. `?remove_from_plex=true` takes them off the Plex server too, `false` leaves them on it with their libraries; one of the two is required | |
| `POST /broadcast` | Write to many people | `message`, `subject?`, `roles?`, `states?`, `plan_ids?`, `manager_ids?`, `labels?`, `dry_run?`, `expected_recipients?` |

A broadcast is sent in two steps: without `dry_run: false` it only says who would get it and where; then send it
with `dry_run: false` and `expected_recipients` set to that number. If the number has changed,
nothing is sent.

## AI assistants (MCP)

`/api/v1/mcp` is an [MCP](https://modelcontextprotocol.io) server (Streamable HTTP) with the same
keys, limits and log. Each address above is a tool, and the assistant sees only the tools its key can
use. **Start with a read only key.** An assistant can misunderstand, or be misled by a text it reads:
with a key that writes, keep the confirmation of each action turned on in the assistant.

Claude Code:

```bash
claude mcp add --transport http accessflow https://accessflow.example.com/api/v1/mcp \
  --header "Authorization: Bearer af_ro_..."
```

Claude (web, desktop, phone): Customize → Connectors → Add custom connector, with that address, sign-in
method "API key" and the key sent as `Authorization: Bearer`. (Where the page has "Request headers"
instead: no sign-in, and the header `authorization` = `Bearer af_ro_...`.) Claude connects from the
internet, so the site must be reachable from outside, over https on port 443.

Others usually take a JSON like this:

```json
{
  "mcpServers": {
    "accessflow": {
      "type": "http",
      "url": "https://accessflow.example.com/api/v1/mcp",
      "headers": {"Authorization": "Bearer af_ro_..."}
    }
  }
}
```

Any assistant works if it can use an MCP server over HTTP and send it a key. Some accept only an OAuth
sign-in, which AccessFlow doesn't have: in December 2026 that is the case of ChatGPT's website and of the
Gemini app. Programs that can't use MCP can call the addresses above.

## Home Assistant

```yaml
# secrets.yaml →  accessflow_key: "Bearer af_ro_..."
rest:
  - resource: https://accessflow.example.com/api/v1/overview
    headers:
      Authorization: !secret accessflow_key
    scan_interval: 900
    sensor:
      - name: AccessFlow to collect
        value_template: "{{ value_json.to_collect }}"
      - name: AccessFlow collected this month
        value_template: "{{ value_json.collected_this_month_cents / 100 }}"
        unit_of_measurement: EUR
```
