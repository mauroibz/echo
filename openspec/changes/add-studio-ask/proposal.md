# Ask: questions about recordings the user chooses

## Why

Ask was withdrawn on 2026-11-01 because it worked in principle and not in practice: across the
library it depended on the model turning a question into keyword searches, and the passages it
found were often not the ones that mattered. The concrete use case now is narrower: a question
about one meeting, or about two or three when the user does not remember in which one something
was said, or about a collection (a client, a round of interviews). The user knows where to look;
Echo only has to read all of it and say honestly when the answer is not there.

## What Changes

- An **Ask** view beside the transcript, next to Minutes and Action items. It asks about the
  shown recording (or the shown linked set) by default. "Add…" widens the scope to other
  recordings or whole collections; the scope stays while the user follows a citation into
  another recording, until "Only this recording" or Start over.
- The list's menu for several selected recordings, and a collection's menu, offer **Ask…**, which
  opens the Ask view with that scope. Echo gets one hook for it (`selection_actions`); it still
  never imports Studio.
- The transcripts in scope are sent whole, with times and speaker names. When they are more
  than one request takes, the recordings that mention the question's words most are sent whole
  and the rest by their summary, and the view says so.
- The model is told to answer only from the transcripts. When they do not hold enough to answer
  it does not answer: it says so first and quotes the passages that come closest, with their
  citations, or says that nothing related was said.
- Every statement cites its place as recording and time; a citation plays the recording there.
- The same server, model and key as summaries (Settings, Summaries). With Anthropic, the
  transcripts are marked for prompt caching, so follow-up questions in the next minutes cost a
  tenth of the first.
- Conversations are kept, per scope: a recording's in its folder, a wider one in the data folder,
  listed under Earlier. Start over deletes one after asking.
- `echo-app ask "QUESTION" ID... | --collection NAME [--json]` for scripts and agents.

## Capabilities

### New Capabilities

- `studio-ask`

### Modified Capabilities

- `extensions`: a `selection_actions(recs, what)` hook for actions on several recordings.

## Impact

`src/echo_studio/ask.py`, `ask_ui.py` (new), `__init__.py`, `llm.py` (a cached context block),
`cli.py`; `src/echo_app/extensions.py`, `ui/window_library.py`, `ui/window_collections.py`;
`tests/test_studio_ask.py` (new), `tests/test_extensions.py`; `docs/guide.md`, `docs/design.md`,
`docs/studio-roadmap.md`, `agents/echo/SKILL.md`, `CHANGELOG.md`. No new dependency.
