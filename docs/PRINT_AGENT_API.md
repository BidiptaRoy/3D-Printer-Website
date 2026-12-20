# Print agent API

For whoever writes the print agent: a program on the workshop's Windows PC that takes the next
print job, slices it with the OrcaSlicer command line, and uploads the result to the Creality K2
through Moonraker. The agent isn't built yet. This API is what it will talk to.

## The safety rule

**The agent must never start a print.** It uploads the sliced file to the printer and stops there.
A person checks that the plate is clear, presses Start on the printer, and marks the job Printing
in the dashboard.

- When uploading to Moonraker (`POST /server/files/upload`), leave out the `print` field or send
  `print=false`. Never call `/printer/print/start` or send G-code to the printer.
- This API refuses `"status": "printing"` with 403, always.
- `done` is accepted only after a person has marked the job Printing.

## Connecting

Set `PRINT_AGENT_TOKEN` on Render to a long random string, and give the agent the same one:

```
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

Send it with every request. Without it, or while the variable is blank, every answer is 401.

```
Authorization: Bearer <token>
```

- Use the site's own domain (`SITE_URL`). Render's `onrender.com` address redirects there, and HTTP
  libraries drop the `Authorization` header when they're redirected to another host.
- Send and expect JSON. An error is `{"error": "what went wrong"}`.
- Run one agent at a time: nothing reserves a job for the agent that asked.
- To change the token, change it on Render and in the agent. The old one stops working at once.

**How often to ask.** Each request wakes the Neon database, which then stays up for 5 minutes, and
Neon's free plan has a monthly limit on that time. Ask every 30 minutes, or only while someone is
at the PC. Asking every minute would keep the database up around the clock and use up the month's
allowance early, which stops the whole store. On a paid Neon plan, ask as often as you like.

## The steps

```
GET next  →  download the STL  →  slice  →  POST gcode-upload  →  PUT the file
          →  POST status: sliced  →  upload to the printer  →  POST status: uploaded
          →  (a person starts the print)  →  POST status: done or failed
```

### `GET /api/print-jobs/next`

The oldest queued job that has a print file, or **204** with no body if there's none. Asking
changes nothing, so asking again returns the same job with a new link.

```json
{
  "id": 12,
  "status": "queued",
  "order": "K7M2XQ4P",
  "item": "Custom figurine (8 cm, engraved base)",
  "quantity": 1,
  "notes": "Use brim.",
  "stl_file": "print-files/3f…c1.stl",
  "filename": "K7M2XQ4P-job12.stl",
  "stl_url": "https://…"
}
```

- `stl_url` works for 5 minutes and needs no token. The file is an `.stl` or a `.3mf`; `filename`
  has the right ending.
- Keep `stl_file`: the status report needs it.

### `POST /api/print-jobs/<id>/gcode-upload`

Asks where to send the sliced file. `.gcode` only, up to 200 MB. `size` is in bytes.

```json
{ "filename": "K7M2XQ4P-job12.gcode", "size": 18233411 }
```

The answer says how to send it, straight to storage, within 15 minutes:

```json
{
  "method": "PUT",
  "url": "https://…",
  "headers": { "Content-Type": "text/x.gcode" },
  "upload": "eyJ…"
}
```

PUT the file to `url` with exactly those headers and **without** the `Authorization` header. Its
size must be the size you gave. Then report `sliced` with the `upload` value.

### `POST /api/print-jobs/<id>/status`

| `status` | When | Also send |
| --- | --- | --- |
| `sliced` | The sliced file is in storage | `stl_file` from `next`, `upload` from `gcode-upload` |
| `uploaded` | It's on the printer, not started | `printer_name` (optional) |
| `done` | The print finished | |
| `failed` | Slicing, uploading or printing failed | `error` (optional), shown to staff |

```json
{ "status": "sliced", "stl_file": "print-files/3f…c1.stl", "upload": "eyJ…" }
```

The answer is the job as it now is: `{"id": 12, "status": "sliced"}`. Sending the same status again
is fine, so after a lost connection just repeat the request.

| Answer | Meaning | What to do |
| --- | --- | --- |
| 400 | Something in the request is wrong or missing | Read `error`; don't repeat it unchanged |
| 401 | The token is missing or wrong | Stop, and tell a person |
| 403 | The agent tried to say a print was started | Never do this |
| 404 | There's no such job | Ask for the next job |
| 409 | The job can't go there now: it was cancelled, moved on, or its print file was replaced | Drop it and ask for the next job |

A failed job stays out of the queue until staff put it back.
