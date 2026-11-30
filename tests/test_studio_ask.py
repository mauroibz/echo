"""Studio's Ask: the scope, what is sent, the prompt's rule on missing information, citations, the
view beside the transcript, the menus' Ask… and `echo-app ask` (fake server, no network)."""

import json

import pytest
from PySide6.QtWidgets import QMenu

from echo_app import cli, collections, extensions
from echo_app.fsutil import atomic_write_json
from echo_app.library import Library
from echo_studio import ask, config, llm, summary
from test_studio import FakeServer, keyring, server, studio  # noqa: F401 - fixtures
from test_ui import lib, pump, qapp, wait_until, window  # noqa: F401 - fixtures
from test_vault import _rec

REPLY = "Se acordó un precio de 10 % más [1 0:06], y Ana lo confirmó [2 1:05]."


def _two(library):
    a = _rec(library, "Charla con Lucía")
    b = _rec(library, "Reunión con Acme")
    b.update(created="2026-10-25T09:00:00-03:00")
    return a, b


def _say(rec, text):
    text = text.strip()
    rec.path("transcript.json").write_text(json.dumps({"segments": [
        {"start": 0.0, "end": 5.0, "text": text, "paragraph": True}], "text": text}))


def _prompt(req) -> tuple[str, str]:
    """(system, user message) of an OpenAI-style request."""
    msgs = req["messages"]
    return msgs[0]["content"], msgs[-1]["content"]


def test_whole_transcripts_and_the_rule_on_missing_information(tmp_path, server):
    a, b = _two(Library(tmp_path / "data"))
    server.reply = REPLY
    answer = ask.ask([b, a], "¿Qué precio se acordó?")
    system, user = _prompt(server.requests[-1])
    assert "do not answer it" in system and "come closest" in system and "[N m:ss]" in system
    # Numbered by date, whole, with times; the question last, after the material.
    assert user.index("## Recording 1") < user.index("Charla con Lucía") < user.index("## Recording 2")
    assert "[0:06] Hablemos del precio." in user and user.rstrip().endswith("Question: ¿Qué precio se acordó?")
    assert [s.rec.id for s in answer.sources] == [a.id, b.id] and answer.read_whole() == 2
    assert ask.sent_note(answer) == ""
    assert ask.citations(answer.text, answer.sources) == [{"n": 1, "id": a.id, "at": 6.0},
                                                          {"n": 2, "id": b.id, "at": 65.0}]


def test_history_goes_after_the_transcripts(tmp_path, server):
    a, _b = _two(Library(tmp_path / "data"))
    ask.ask([a], "¿Y el cierre?", history=[("¿Qué precio?", "10 % [1 0:06]")])
    _system, user = _prompt(server.requests[-1])
    assert user.index("Transcript:") < user.index("Earlier in this conversation") < user.index("Question:")


def test_without_transcripts_nothing_is_sent(tmp_path, server):
    library = Library(tmp_path / "data")
    rec = library.create("Sin texto", "imported", duration=10.0)
    with pytest.raises(ValueError, match="transcript"):
        ask.ask([rec], "¿Algo?")
    assert server.requests == []


def test_anthropic_caches_the_transcripts(monkeypatch):
    monkeypatch.setattr(config, "load", lambda: config.Config("https://api.anthropic.com/v1", "modelo-a"))
    sent = []
    monkeypatch.setattr(llm, "_request", lambda url, payload, timeout, key=None, extra=None: sent.append(payload)
                        or {"content": [{"type": "text", "text": "Hola"}], "stop_reason": "end_turn"})
    assert llm.complete("Sistema", "Pregunta", context="Transcripciones") == "Hola"
    content = sent[-1]["messages"][0]["content"]
    assert content == [{"type": "text", "text": "Transcripciones", "cache_control": {"type": "ephemeral"}},
                       {"type": "text", "text": "Pregunta"}]
    llm.complete("Sistema", "Pregunta")
    assert sent[-1]["messages"][0]["content"] == "Pregunta"  # no context, no blocks


def test_over_the_budget(tmp_path, monkeypatch):
    library = Library(tmp_path / "data")
    a, b = _two(library)
    c = _rec(library, "Otra charla")
    c.update(created="2026-10-26T09:00:00-03:00")
    # b mentions the question's word; a has a summary; c, longer, has neither.
    _say(b, "El presupuesto es alto. " * 3)
    _say(c, "Otra cosa. " * 30)
    atomic_write_json(a.path(summary.FILE), {"version": 1, "text": "- Lucía habló del precio."})
    sources, texts = ask.plan(ask.transcribed([a, b, c]), "¿Cuál es el presupuesto?", 150)
    how = {s.rec.id: s.how for s in sources}
    assert how == {a.id: ask.SUMMARY, b.id: ask.WHOLE, c.id: ask.TITLE}
    assert texts[a.id] == "- Lucía habló del precio." and c.id not in texts
    text = ask.material(sources, texts)
    assert "Sent: only its summary" in text and "Sent: only its title" in text
    assert ask.sent_note(ask.Answer("x", sources)).startswith("Read whole: 1 of 3")
    # One recording longer than the budget: the lines with the question's words and their neighbours.
    sources, texts = ask.plan([a], "cierre", 60)
    assert sources[0].how == ask.PASSAGES and "[1:05] Y ahora el cierre." in texts[a.id]


def test_citations_as_links(tmp_path):
    a, b = _two(Library(tmp_path / "data"))
    two = [ask.Source(1, a, ask.WHOLE), ask.Source(2, b, ask.SUMMARY)]
    text = "Dijo [1 0:06; 2] y [1 0:06, 1:05], no [una nota] ni [7 0:10] ni [un link](https://x)."
    out = ask.linked(text, two)
    assert f"[Charla con Lucía 0:06](echo:{a.id}@6)" in out and f"[Reunión con Acme](echo:{b.id})" in out
    assert f"(echo:{a.id}@65)" in out
    assert "[una nota]" in out and "[7 0:10]" in out and "[un link](https://x)" in out
    one = ask.linked("Fue [0:06].", [ask.Source(1, a, ask.WHOLE)])  # one recording: the time alone will do
    assert one == f"Fue [[0:06](echo:{a.id}@6)]."
    assert ask.parse_link(f"echo:{a.id}@6") == (a.id, 6.0) and ask.parse_link(f"echo:{b.id}") == (b.id, None)


def test_cli(tmp_path, server, capsys, studio):
    from echo_app import settings

    s = settings.load()[0]
    s.data_dir = str(tmp_path / "data")
    settings.save(s)
    a, b = _two(Library(tmp_path / "data"))
    collections.file([a, b], "Acme")
    server.reply = REPLY
    assert cli.main(["ask", "¿Qué precio?", a.id, b.id]) == 0
    out = capsys.readouterr().out
    assert out.startswith(REPLY) and f"[1] {a.id}  2026-10-24  Charla con Lucía" in out
    assert cli.main(["ask", "¿Qué precio?", "--collection", "acme", "--json"]) == 0
    d = json.loads(capsys.readouterr().out)
    assert [r["id"] for r in d["recordings"]] == [a.id, b.id] and d["recordings"][0]["sent"] == "whole"
    assert d["citations"][1] == {"n": 2, "id": b.id, "at": 65.0, "at_stamp": "1:05"}
    assert cli.main(["ask", "¿Qué?"]) == 2
    assert cli.main(["ask", "¿Qué?", "--collection", "nada"]) == 2
    config.save(config.Config("", ""))
    assert cli.main(["ask", "¿Qué?", a.id]) == 3


def _attach(window):
    import echo_studio

    echo_studio.attach_window(window)


def _view(window):
    from echo_studio.ask_ui import AskView

    k, view = next((k, v) for k, v in enumerate(window.views.views(), 1) if isinstance(v, AskView))
    return k, view


def test_ask_view(window, lib, server, studio):
    a, b = _two(lib)
    window.model.refresh()
    _attach(window)
    k, view = _view(window)
    window._select(a.id)
    window.views.buttons[k].click()
    assert view.scope() == [lib.get(a.id)] or [r.id for r in view.scope()] == [a.id]
    assert view.box.isVisible() and "this recording" in view.scope_label.text()
    server.reply = "No hay información suficiente para responder eso. Lo más cercano: [1 0:06]."
    view.box.setText("¿Qué precio se acordó?")
    view.ask()
    assert wait_until(lambda: not view.busy and view.turns)
    assert "No hay información suficiente" in view.text.toPlainText()
    assert f"[0:06](echo:{a.id}@6)" in view._shown(view.turns[0])
    assert ask.load(lib, ask.scope_for(lib, [lib.get(a.id)]))[0]["question"] == "¿Qué precio se acordó?"
    # Another recording shown: its own conversation (none yet); back again, the first one is there.
    window._select(b.id)
    pump(50)
    assert view.turns == [] and [r.id for r in view.scope()] == [b.id]
    window._select(a.id)
    pump(50)
    assert [t["question"] for t in view.turns] == ["¿Qué precio se acordó?"]
    assert "No hay información suficiente" in view.text.toPlainText()
    # Widened: the scope stays while a citation opens another recording.
    view.set_scope([lib.get(a.id), lib.get(b.id)], "2 recordings")
    assert view.only_btn.isVisibleTo(view) and "2 recordings" in view.scope_label.text() and view.turns == []
    server.reply = REPLY
    view.box.setText("¿Qué precio?")
    view.ask()
    assert wait_until(lambda: not view.busy and view.turns)
    from PySide6.QtCore import QUrl

    view._open(QUrl(f"echo:{a.id}@6"))
    pump(50)
    assert window.current().id == a.id and len(view.scope()) == 2 and view.turns
    view.unpin()
    assert [r.id for r in view.scope()] == [a.id] and len(view.turns) == 1
    # The wider conversation comes back from Earlier.
    view._fill_earlier()
    acts = view.earlier_menu.actions()
    assert len(acts) == 1 and "2 recordings" in acts[0].text() and "¿Qué precio?" in acts[0].text()
    acts[0].trigger()
    assert len(view.scope()) == 2 and [t["question"] for t in view.turns] == ["¿Qué precio?"]


def test_an_answer_is_kept_when_the_user_leaves(window, lib, server, studio, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    a, b = _two(lib)
    window.model.refresh()
    _attach(window)
    _k, view = _view(window)
    window._select(a.id)
    view.box.setText("¿Qué precio?")
    view.ask()
    window._select(b.id)  # gone before the answer arrives
    assert wait_until(lambda: ask.load(lib, ask.scope_for(lib, [lib.get(a.id)])))
    pump(50)
    assert view.turns == [] and not view.busy and view.box.isEnabled()
    window._select(a.id)
    pump(50)
    assert len(view.turns) == 1
    # Start over asks first, then deletes it.
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.No)
    view.clear()
    assert len(view.turns) == 1
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    view.clear()
    assert view.turns == [] and not lib.get(a.id).path(ask.FILE).exists()


def test_saved_conversations(tmp_path, server):
    lib = Library(tmp_path / "data")
    a, b = _two(lib)
    c = _rec(lib, "Otra charla")
    collections.file([a, b], "Acme")
    a, b = lib.get(a.id), lib.get(b.id)
    one = ask.scope_for(lib, [a])
    assert one.kind == "recording" and ask.path_of(lib, one) == a.path(ask.FILE)
    coll = ask.scope_for(lib, [a, b], "“Acme”")
    assert coll.kind == "collection" and coll.name == "Acme"
    loose = ask.scope_for(lib, [b, c])
    assert loose.kind == "recordings" and ask.path_of(lib, loose) == ask.path_of(lib, ask.scope_for(lib, [c, b]))
    assert ask.path_of(lib, loose) != ask.path_of(lib, coll)
    server.reply = REPLY
    for n in range(ask.HISTORY_TURNS + 2):
        answer = ask.ask([a, b], f"Pregunta {n}", [(t["question"], t["answer"]) for t in ask.load(lib, coll)])
        ask.save_turn(lib, coll, f"Pregunta {n}", answer)
    turns = ask.load(lib, coll)
    assert len(turns) == ask.HISTORY_TURNS + 2 and turns[0]["sources"][1] == {"n": 2, "id": b.id, "sent": "whole"}
    _system, user = _prompt(server.requests[-1])
    assert "Q: Pregunta 0" not in user and f"Q: Pregunta {ask.HISTORY_TURNS}" in user  # only the last ones go
    assert [sc.kind for sc, _t in ask.earlier(lib)] == ["collection"]
    lib.delete(b)  # a recording deleted since: its citation stays as plain text
    gone = ask.linked(turns[0]["answer"], ask.sources_of(lib, turns[0]))
    assert f"(echo:{a.id}@6)" in gone and "[2 1:05]" in gone


def test_ask_from_the_menus(window, lib, server, studio):
    a, b = _two(lib)
    collections.file([a, b], "Acme")
    window.model.refresh()
    _attach(window)
    recs = [lib.get(a.id), lib.get(b.id)]
    acts = extensions.gather("selection_actions", recs, "“Acme”")
    assert [t for t, _ic, _fn in acts] == ["Ask…"]
    m = QMenu()
    window._extension_actions(m, recs, "“Acme”")
    assert [x.text() for x in m.actions()] == ["Ask…"]
    acts[0][2]()
    k, view = _view(window)
    assert window.views.buttons[k].isChecked() and [r.id for r in view.scope()] == [a.id, b.id]
    assert "“Acme”" in view.scope_label.text()
    config.save(config.Config("", ""))
    assert extensions.gather("selection_actions", recs, "x") == []


def test_scope_dialog(window, lib, server, studio):
    from PySide6.QtCore import Qt

    from echo_studio.ask_ui import ScopeDialog

    a, b = _two(lib)
    c = _rec(lib, "Otra charla")
    collections.file([a, b], "Acme")
    d = ScopeDialog(lib, {c.id})
    assert d.checked()[0] == [lib.get(c.id)] or [r.id for r in d.checked()[0]] == [c.id]
    d.list.item(0).setCheckState(Qt.CheckState.Checked)  # the collection, first
    recs, what = d.checked()
    assert {r.id for r in recs} == {a.id, b.id, c.id} and what == "3 recordings"
    d.list.item([d.list.item(i).data(Qt.ItemDataRole.UserRole) for i in range(d.list.count())]
                .index(("rec", c.id))).setCheckState(Qt.CheckState.Unchecked)
    assert d.checked()[1] == "“Acme”"
    d.filter.setText("acme")
    rows = range(d.list.count())
    shown = {d.list.item(i).data(Qt.ItemDataRole.UserRole) for i in rows if not d.list.isRowHidden(i)}
    assert shown == {("collection", "Acme"), ("rec", a.id), ("rec", b.id)}  # the collection and its recordings
