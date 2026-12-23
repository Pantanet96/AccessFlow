# API

Lets other programs read AccessFlow's data: Home Assistant, n8n, scripts, AI assistants.
It is **off by default** and, for now, read only.

## Turn it on

1. Settings → API → **Turn on the API**.
2. **New key**: a name (one key for each program), how long it lasts, your password.
3. Copy the key. It is shown once: only a fingerprint is stored.

```bash
curl -H "Authorization: Bearer af_ro_..." https://accessflow.example.com/api/v1/overview
```

Tools that can't send `Authorization` can use the header `X-API-Key`. A key in the address
(`?api_key=`) is not accepted: addresses end up in logs.

## What a key can see

Everything a superadmin sees: names, email addresses, payments, notes, activity log. It can't
change anything. Passwords, tokens, invite links, settings and other keys never come out.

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
| 404 | `not_found` | No such address or item |
| 422 | `invalid_request` | A parameter is wrong, the message says which |
| 429 | `rate_limited` | Over 120 requests a minute with one key |
| 429 | `too_many_attempts` | Five wrong keys from one address: it waits longer each time. Good keys from there keep working |
| 503 | `plex_unavailable`, `maintenance` | Plex does not respond; a backup is being restored |

On 429 (and `maintenance`) wait the seconds given in `Retry-After`.

## Endpoints

All `GET`, under `/api/v1`. The full description, for tools that import OpenAPI, is at
`/api/v1/openapi.json` (with a key).

| Address | What | Parameters |
|---|---|---|
| `/me` | The key in use, version, time zone, currency | |
| `/overview` | Where things stand, in one call | |
| `/users` | People | `q`, `state` (repeatable), `role`, `label`, `plan_id`, `manager_id` (0 = none), `expires_within`, `limit`, `offset` |
| `/users/{id}` | One person, with libraries, notes, renewals | |
| `/collect` | Who has to pay, most overdue first | `days`, `limit`, `offset` |
| `/renewals/pending` | Renewals waiting for their payment | `limit`, `offset` |
| `/removals` | Subscription over, still on Plex | |
| `/invites` | Invites not accepted yet | |
| `/plans` | Plans, retired ones included | |
| `/libraries` | Libraries on the Plex server | |
| `/reports/summary` | One month of money | `month` (`YYYY-MM`) |
| `/reports/monthly` | Collected month by month | `months` (12, at most 60) |
| `/payments` | Payments recorded | `from`, `to` (`YYYY-MM-DD`), `limit`, `offset` |
| `/audit` | Activity log | `user_id`, `action`, `from`, `to`, `before_id`, `limit` |
| `/jobs` | Automatic jobs | |

`state` is one of `active`, `soon` (expires within 7 days), `expired`, `suspended` (access off),
`off` (removed from AccessFlow), `none` (no subscription), `staff`.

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
