"""Questions answered from the recordings the user chooses: one, a few, or a collection (stdlib only).

The first Ask searched the whole library with keywords the model wrote and missed what mattered
(withdrawn 2026-11-01). Here the user names the scope and everything in it is read: the timed
transcripts go whole while they fit in one request. Beyond that, the recordings that mention the
question's words most go whole and the rest by their summary or title, so the model can still
point at them. The model is told not to answer when the transcripts do not say, and to quote what
comes closest instead. Citations are [N m:ss], recording N of the scope at that time.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from echo_app import export
from echo_app.library import T_DONE, Recording, fold_tag

from . import config, llm, summary

# Characters of material in one request. Anthropic: ~140,000 tokens of Spanish with its time
# stamps, under a 200,000-token context with room for thinking and the answer. Other servers'
# context is unknown; summaries already send 60,000 characters in one request to them.
BUDGET_ANTHROPIC = 500_000
BUDGET_OTHER = 100_000
PASSAGE_LINES = 3  # lines either side of a matching line, for one recording longer than the budget

WHOLE, PASSAGES, SUMMARY, TITLE = "whole", "passages", "summary", "title"

PROMPT = """You answer questions about recorded meetings using only their transcripts, given before
the question. Each recording starts with a heading "## Recording N", then its title, date and
who took part; in its transcript each line starts with its time, [m:ss], and "Name:" marks who
speaks.

Rules:
- Answer only from what the recordings say. Do not use outside knowledge, do not guess and do
  not fill gaps with what is usual or likely.
- If they do not contain enough to answer the question, do not answer it. Say so plainly in the
  first sentence (for example "No hay información suficiente para responder eso."), then list
  the passages that come closest, if any: what was said, quoted or closely paraphrased, with its
  citation, and what is missing to answer. If nothing related was said, say only that.
- Cite every statement with where it comes from: [N m:ss], the recording's number and the time
  copied from its line, for example [2 14:05]. Several places: [1 3:10] [2 0:45].
- A recording given only by its summary or its title has no times: cite it as [N], and say that
  its transcript was not read when the answer depends on it.
- Say who said what when it matters, and in which meeting when there is more than one.
- Answer in the language of the question, briefly, in Markdown, with no preamble."""

HOW = {WHOLE: "the whole transcript",
       PASSAGES: "only the passages with the question's words (the recording is too long to send whole)",
       SUMMARY: "only its summary: its transcript was not read",
       TITLE: "only its title: its transcript was not read"}


@dataclass
class Source:
    n: int
    rec: Recording
    how: str


@dataclass
class Answer:
    text: str
    sources: list[Source] = field(default_factory=list)

    def read_whole(self) -> int:
        return sum(1 for s in self.sources if s.how == WHOLE)


def budget(cfg: config.Config) -> int:
    return BUDGET_ANTHROPIC if llm.is_anthropic(cfg.llm_url) else BUDGET_OTHER


def has_transcript(rec: Recording) -> bool:
    """Without reading it: the window asks this of every recording in a scope, or the library."""
    return rec.transcript_status() == T_DONE


def transcribed(recs) -> list[Recording]:
    """The recordings that can be asked about, oldest first, each once."""
    seen, out = set(), []
    for r in recs:
        if r.id not in seen and has_transcript(r):
            seen.add(r.id)
            out.append(r)
    return sorted(out, key=lambda r: r.meta.created)


def words(question: str) -> list[str]:
    return [w for w in dict.fromkeys(re.findall(r"\w+", fold_tag(question))) if len(w) > 3]


def mentions(text: str, ws: list[str]) -> int:
    """How often the question's words come up in a text, as prefixes, without case or accents."""
    have = re.findall(r"\w+", fold_tag(text))
    return sum(1 for h in have for w in ws if h.startswith(w))


def passages(timed: str, ws: list[str], limit: int) -> str:
    """The lines of a timed transcript with the question's words, and their neighbours."""
    lines = timed.splitlines()
    keep: set[int] = set()
    for i, line in enumerate(lines):
        if ws and mentions(line, ws):
            keep.update(range(max(0, i - PASSAGE_LINES), min(len(lines), i + PASSAGE_LINES + 1)))
    out, last = [], -2
    for i in sorted(keep):
        if i != last + 1 and out:
            out.append("…")
        out.append(lines[i])
        last = i
    return "\n".join(out)[:limit] or timed[:limit]


def plan(recs: list[Recording], question: str, limit: int) -> tuple[list[Source], dict[str, str]]:
    """How each recording goes (numbered by date) and its text, within `limit` characters."""
    timed = {r.id: export.with_timestamps(r) for r in recs}
    texts: dict[str, str] = {}
    how: dict[str, str] = {}
    if sum(len(t) for t in timed.values()) <= limit:
        how = {r.id: WHOLE for r in recs}
        texts = dict(timed)
    elif len(recs) == 1:
        how[recs[0].id] = PASSAGES
        texts[recs[0].id] = passages(timed[recs[0].id], words(question), limit)
    else:
        ws = words(question)
        # Those that mention the question most go whole; a newer one first when they tie.
        ranked = sorted(recs, key=lambda r: (mentions(timed[r.id], ws), r.meta.created), reverse=True)
        summaries = {r.id: (summary.load(r) or {}).get("text", "") for r in recs}
        # Room is kept for every summary first, so a big transcript does not crowd the rest out;
        # going whole costs a recording its transcript less the summary it no longer needs.
        left = limit - sum(len(t) for t in summaries.values())
        for r in ranked:
            extra = len(timed[r.id]) - len(summaries[r.id])
            if extra <= left:
                how[r.id], texts[r.id] = WHOLE, timed[r.id]
                left -= extra
        used = sum(len(texts[i]) for i in texts)
        for r in ranked:
            if r.id in how:
                continue
            if summaries[r.id] and used + len(summaries[r.id]) <= limit:
                how[r.id], texts[r.id] = SUMMARY, summaries[r.id]
                used += len(summaries[r.id])
            else:
                how[r.id] = TITLE
    return [Source(n, r, how[r.id]) for n, r in enumerate(recs, 1)], texts


def material(sources: list[Source], texts: dict[str, str]) -> str:
    blocks = []
    for s in sources:
        head = summary._header(s.rec)
        if s.rec.meta.collection:
            head += f"\nCollection: {s.rec.meta.collection}"
        body = texts.get(s.rec.id, "").strip()
        label = "Transcript" if s.how in (WHOLE, PASSAGES) else "Summary"
        block = f"## Recording {s.n}\n\n{head}\nSent: {HOW[s.how]}"
        blocks.append(block + (f"\n\n{label}:\n\n{body}" if body else ""))
    return "\n\n".join(blocks)


def _history(history: list[tuple[str, str]]) -> str:
    if not history:
        return ""
    return "Earlier in this conversation:\n\n" + "\n\n".join(f"Q: {q}\nA: {a}" for q, a in history) + "\n\n"


def ask(recs, question: str, history: list[tuple[str, str]] | None = None,
        cfg: config.Config | None = None) -> Answer:
    """The answer to `question` from the recordings `recs`, citing them as [N m:ss]. Raises
    ValueError when none has a transcript, llm.LLMError when the server fails."""
    cfg = cfg or config.load()
    recs = transcribed(recs)
    if not recs:
        raise ValueError("none of these recordings has a transcript yet")
    question = question.strip()
    if not question:
        raise ValueError("ask something")
    sources, texts = plan(recs, question, budget(cfg))
    user = f"{_history(history or [])}Question: {question}"
    text = llm.complete(PROMPT, user, cfg, context=material(sources, texts))
    if not text.strip():
        raise llm.LLMError("the server returned an empty answer")
    return Answer(text.strip(), sources)


# ---- citations ----

_BRACKET = re.compile(r"\[([^\[\]\n]{1,120})\](?!\()")
_PIECE = re.compile(r"^\s*(?:(?:recording\s*|r|#)?(\d{1,3})(?=\s|$|·|@))?[\s·@]*(\d{1,2}:\d{2}(?::\d{2})?)?\s*$",
                    re.IGNORECASE)


def seconds(stamp: str) -> float:
    sec = 0
    for p in stamp.split(":"):
        sec = sec * 60 + int(p)
    return float(sec)


def _pieces(inside: str, count: int) -> list[tuple[int, float | None]] | None:
    """"2 14:05; 3 0:45" -> [(2, 845.0), (3, 45.0)]; None when it is not a citation."""
    out: list[tuple[int, float | None]] = []
    last = None
    for part in re.split(r"[;,]", inside):
        m = _PIECE.match(part)
        if not m or not (m.group(1) or m.group(2)):
            return None
        n = int(m.group(1)) if m.group(1) else last if last is not None else 1 if count == 1 else None
        if n is None or not 1 <= n <= count:
            return None
        out.append((n, seconds(m.group(2)) if m.group(2) else None))
        last = n
    return out


def citations(text: str, sources: list[Source]) -> list[dict]:
    """Every place the answer cites: the recording's number and id, and the second (None for a
    recording cited without a time), in the order cited."""
    out = []
    for m in _BRACKET.finditer(text):
        for n, at in _pieces(m.group(1), len(sources)) or []:
            out.append({"n": n, "id": sources[n - 1].rec.id, "at": at})
    return out


def _short(title: str, limit: int = 26) -> str:
    title = re.sub(r"[\[\]]", "", " ".join(title.split()))
    return title if len(title) <= limit else title[:limit - 1].rstrip() + "…"


def linked(text: str, sources: list[Source]) -> str:
    """The answer with each citation as a Markdown link the view opens (echo:ID@SECONDS), shown as
    the time when one recording is in scope, and as its short title and the time when several are."""
    one = len(sources) == 1

    def link(n: int, at: float | None) -> str:
        rec = sources[n - 1].rec
        when = export.stamp(at) if at is not None else ""
        label = when if one else " ".join(x for x in (_short(rec.meta.title), when) if x)
        return f"[{label or _short(rec.meta.title)}](echo:{rec.id}{f'@{at:g}' if at is not None else ''})"

    def one_bracket(m: re.Match) -> str:
        got = _pieces(m.group(1), len(sources))
        if got is None:
            return m.group(0)
        return "[" + "; ".join(link(n, at) for n, at in got) + "]"

    return _BRACKET.sub(one_bracket, text)


def parse_link(url: str) -> tuple[str, float | None] | None:
    """echo:ID@SECONDS -> (id, seconds); echo:ID -> (id, None)."""
    if not url.startswith("echo:"):
        return None
    rid, sep, at = url[5:].partition("@")
    if not rid:
        return None
    if not sep:
        return rid, None
    try:
        return rid, float(at)
    except ValueError:
        return rid, None


def sent_note(answer: Answer) -> str:
    """What the view and the CLI say about what was read, when not everything went whole."""
    n, whole = len(answer.sources), answer.read_whole()
    if whole == n:
        return ""
    if n == 1:
        return "The recording is too long to send whole: only the passages with the question's words were read."
    return (f"Read whole: {whole} of {n} recordings, those that mention the question most; "
            "the rest only by their summary or title.")
