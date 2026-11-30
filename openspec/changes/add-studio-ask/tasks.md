# Tasks

- [x] 1.1 `llm.complete(context=...)`: a cached block for Anthropic, joined for other servers; tests
- [x] 1.2 `ask.py`: scope material within the budget (whole, by summary, by title), the prompt,
  citations parsed and linked; tests with the fake server
- [x] 1.3 `selection_actions` hook in the list's and the collection's menus; extension test
- [x] 1.4 Ask view: scope row (Add…, Only this recording), conversation, citations that play,
  status of what was sent; opened from the menus; UI tests offscreen
- [x] 1.5 `echo-app ask` with `--collection` and `--json`; tests
- [x] 1.6 Docs: guide, design, studio roadmap, agent skill, changelog
- [x] 1.8 Conversations saved per scope (recording folder, data folder's ask/), Earlier menu,
  Start over confirms; only the last six turns sent; tests
- [ ] 1.7 Needs a person: ask real questions on the user's own recordings through their server

## Blocked

- 1.7 needs the user and their server. With Studio set up (Settings, Summaries), open a meeting,
  choose Ask and ask (a) something said in it: the answer cites times that play the right passage;
  (b) something never discussed: the reply starts by saying there is not enough information and
  quotes the closest passages, without an answer. Then select two or three meetings, Ask… from the
  list's menu, and ask where a topic came up; and ask a collection larger than 500,000 characters
  and check the line under the answers says how many were read whole. Until this is done the
  change is not archived, like the other Studio changes.
