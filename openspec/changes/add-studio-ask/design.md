# Design: Ask

## Scope instead of retrieval

The first Ask searched the library with keywords the model wrote, and missed. Here the user
names the scope, and everything in it is read. One request carries up to `ask.BUDGET` characters
of timed transcript: 500,000 for Anthropic (about 140,000 tokens of Spanish with its time stamps,
under a 200,000-token context with room for the answer and thinking) and 100,000 for other
servers, whose context is unknown (a local server is often set up with 32,000 tokens; the
summaries already send 60,000 characters in one request). A typical meeting of an hour is
40,000 to 60,000 characters, so a few meetings, or a small collection, go whole.

When the scope is larger, recordings are ranked by how many of the question's words (longer
than three letters, folded as tags are) their text holds, and sent whole in that order while
they fit. The rest go by their summary when they have one, and by title and date otherwise, so
the model can say "this may be in X, whose transcript was not read". The view and the CLI say
how many went whole. No embeddings and no second index: the user picks the haystack, and the
ranking only decides what goes whole in an oversized one.

A single recording longer than the budget alone (about ten hours) sends the lines with the
question's words and three lines either side, as the first Ask did.

## The prompt

Rules, in the order the model should weigh them: only from the transcripts; when they are not
enough, do not answer, say so in the first line and quote the passages that come closest with
their citations (or say nothing related was said); cite every statement as `[N m:ss]`; recordings
sent by summary are cited as `[N]` and flagged as unread; answer in the question's language,
briefly. The recordings are numbered in the order of their date, each under a header with its
number, title, date, collection and people.

Citations are `[N m:ss]` even for one recording: one format to parse and to ask for. In the view
they become links whose text is the recording's short title and the time (just the time when
the scope is one recording); a click shows that recording and plays from there.

## Quota and key

The same `llm.complete` as summaries, so the same server, model, key and keyring. Questions do
not wait in the summaries' queue: someone asking is waiting for the answer, and one question at
a time per view is all the window sends. `llm.complete` gains `context`, text sent before the
user's message: with Anthropic it is a content block with `cache_control` (ephemeral, five
minutes), so a follow-up question reads the transcripts from the cache at a tenth of the price;
other servers get it joined to the message, where OpenAI-style servers cache the prefix on
their own. The conversation so far goes after the context, so the cached prefix does not change.

## Where it lives

A view beside the transcript (`add_view`), not a page of the rail: a question is about
recordings the user is looking at, and citations open them in the same place. The scope is
pinned once the user widens it, so following a citation into another recording keeps the
conversation. Without widening, it follows the shown recording or linked set, and a new subject
starts a new conversation, as before.

Echo's list and collection menus need a way in: `selection_actions(recs, what) -> [(text, icon,
callable)]`, called when the menu for several recordings or for a collection opens. `what`
describes them ("3 recordings", "“Acme”"). Studio returns "Ask…".

Conversations are saved, per scope (changed after first use: the user left a recording and came
back to an empty view). Plain files, as everything else: about one recording, `ask.json` in its
folder, so it goes with the recording; about more, `<data>/ask/<key>.json`, where the key is the
set's id, the collection's folded name (hashed) or the hash of the sorted recording ids, so asking
about the same recordings again continues the conversation. A turn keeps the question, the answer
as the model wrote it, when, the server and model, what was read whole, and its sources by number
and recording id; links are made again when shown, and a deleted recording's citations stay plain
text. Earlier lists the wider conversations. Only the last six turns go with a new question.
`echo-app ask` does not save: scripts would fill the window's conversations.

## Decisions made while implementing

- Whether a recording can be asked about is `transcript_status() == done`, not reading its
  transcript: the scope label and the Add… dialog ask it of every recording of a collection or of
  the library.
- Beyond the budget, room is kept for every recording's summary before any goes whole, so one long
  transcript cannot push all the others down to their titles.
- A citation without a recording number (`[14:05]`) is read as recording 1 when there is only one;
  with several it stays plain text rather than guess.
- Following a citation from a linked set into one of its parts pins the set as the scope, since the
  shown subject changes from the set to the part.
- Studio's `open_ask` shows the newest recording of the scope unless one of them is already shown,
  so the Ask view has a recording beside it.
- The answer is saved from the worker thread, before the window hears of it, so leaving the
  recording or the scope while a question runs loses nothing; the box is freed for the new scope.
- A collection's conversation is the collection's while the scope covers all of its transcribed
  recordings, so a recording added to it later does not start another.
- The refusal message of `llm.complete` no longer says "summarize": it is shared by Ask.
