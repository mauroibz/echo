---
name: echo
description: Read meeting minutes and action items from Echo, the meeting recorder on this machine. Use when asked what was said or agreed in a meeting, to list today's meetings, or to load a meeting's action items into a task tracker (Plane, Trello, Jira). Echo only reads here; loading items into the tracker is the caller's job.
---

# Reading Echo's meetings

Echo records meetings, transcribes them locally and, with Echo Studio, writes minutes: a summary
and action items the user polished (edited, given context, discarded). Everything below reads
what Echo saved and sends nothing anywhere. JSON keys are only ever added, never renamed.

## Commands

```sh
echo-app meetings --since today --json      # recordings with minutes, newest first
echo-app meetings --starred --json          # the meetings the user starred
echo-app minutes ID --json                  # one meeting: summary and action items
echo-app actions --since 2026-10-01 --json  # action items across meetings
echo-app actions --owner "Sofía Paz" --json # one person's items
echo-app actions --ready --json             # the items the user switched on for the tracker
echo-app meetings --unprocessed --json      # meetings not yet reviewed and fully sent
echo-app item REC UID --sent REF --url URL  # say an item is in the tracker
echo-app item REC UID --failed "why"        # say it could not be sent
echo-app export ID --format md              # the full transcript, with speakers
echo-app bundle ID... --parts summary,actions   # several meetings as Markdown: transcript, summary, actions
echo-app collections --json                 # batches the user filed apart from the day-to-day list
echo-app bundle --collection NAME           # a whole collection as Markdown, oldest first
echo-app list --collection NAME --json      # a collection's recordings ('' for those in none)
echo-app info ID --json                     # the recording itself
```

One command is not a read: `echo-app ask "QUESTION" ID... --json` (or `--collection NAME`) sends
those transcripts to the user's summaries server and returns its answer, with each citation as a
recording id and second. It says so when the transcripts do not answer the question. Prefer reading
the minutes; use it when the user asks for it or the minutes do not cover the question.

`--since` and `--until` take `YYYY-MM-DD`, `today` or `yesterday`.

## What an action item holds

```json
{"uid": "3f9c2a7b1e", "index": 0, "text": "Plan de pruebas del onboarding",
 "description": "Cubrir el alta con y sin tarjeta; Sofía lo quiere antes de la demo del jueves.",
 "owner": "Sofía Paz", "owner_email": "sofia@acme.example",
 "due": "2026-11-04", "at": 760.0, "at_stamp": "12:40",
 "context": "a line the user added for whoever picks it up",
 "note": "the user's own note",
 "edited": true, "added_by_user": false, "discarded": false, "done": false,
 "state": "ready", "tracker": null, "failure": null,
 "quote": "Sofía Paz: ¿Te encargás del plan de pruebas? ...",
 "recording": "20261031-110000-ab12", "title": "Product sync", "created": "2026-10-31T11:00:00-03:00"}
```

- `text` is the item's title as the user left it; prefer it over anything in the summary.
- `description` says what exactly and why, from what was said: the tracker item's body.
- `context` is the user's addition for whoever picks it up: carry it into the description too.
- `note` is the user's private note: do not put it in the tracker.
- `quote` is what was said around `at`; include it so the item can be checked.
- Discarded items are left out unless `--discarded` is given: the user threw them out.
- `done` is the user's own check mark in Echo. It is not the tracker's status: do not report
  items as late or pending from Echo's data.
- Meeting dicts may carry more keys as Echo grows (the calendar event, attendees' emails).

## Sending items to a tracker

The user decides what goes, item by item: an item is `proposed` until they switch it on for the
tracker in Echo, which makes it `ready`. Most items are not meant for a tracker, so send only the
`ready` ones, and say what happened to each:

1. `echo-app actions --ready --json` lists them, across meetings.
2. Create each in the tracker. Map `owner` / `owner_email` to the tracker's member. Put the
   `description`, the user's `context`, the `quote` and the meeting's title and date in its body.
   Never the `note`.
3. Right after creating one, `echo-app item <recording> <uid> --sent <REF> --url <link>`. The
   item shows as sent in Echo, with the link, and Echo does not change it after that.
4. If one cannot be created (no project for it, an unknown person), `echo-app item <recording>
   <uid> --failed "<why, for the user>"`. The user sees why, fixes the item in Echo and switches
   it on again, so it is listed as ready once more.

Use `uid`, not `index`, to name an item: it stays the same when the user summarizes the meeting
again. A `ready` item is already approved, so do not ask the user to approve it again; asking
about a possible duplicate in the tracker is fine. A meeting is processed (`tracker.processed`
in `minutes --json`) when the user marked it reviewed (`tracker.ready_at`) and no item is left
`ready` or `failed`. Only `ready` items can be marked; `echo-app item` exits 1 otherwise.
