"""Speaker labels: features, clustering, the worker stage, voices, naming and exports."""

import json

import numpy as np
import pytest

from echo_app import dictionary, export, importer
from echo_app.library import Library
from echo_app.worker import speakers
from echo_app.worker.planning import join_text
from test_ui import _transcribed, lib, pump, qapp, wait_until, wav, window  # noqa: F401 - fixtures
from test_worker import StubEngine, speechy_wav


def _voice(seed, noise=0.05, rng=np.random.default_rng(0)):
    base = np.random.default_rng(seed).normal(size=256)
    v = base / np.linalg.norm(base) + rng.normal(scale=noise, size=256) / 16
    return v / np.linalg.norm(v)


def test_fbank_shape_and_mean():
    x = (np.sin(np.arange(16000) / 5) * 8000).astype(np.int16)
    f = speakers.fbank(x)
    assert f.shape == (98, 80) and abs(float(f.mean())) < 1e-4
    assert speakers.fbank(np.zeros(100, np.int16)).shape == (0, 80)


def test_cluster_two_voices():
    embs = np.stack([_voice(1) for _ in range(5)] + [_voice(2) for _ in range(4)])
    groups = speakers.cluster(embs)
    assert len(set(groups[:5])) == 1 and len(set(groups[5:])) == 1 and groups[0] != groups[5]


def test_label_numbers_in_order_short_passages_and_monologues():
    passages = [(i * 10.0, i * 10.0 + 9) for i in range(6)]
    embs = {0: _voice(1), 1: _voice(2), 3: _voice(2), 4: _voice(1), 5: _voice(1)}  # passage 2 is short
    labels, centroids = speakers.label(passages, embs)
    assert labels == [1, 2, 2, 2, 1, 1] and set(centroids) == {1, 2}
    assert speakers.label(passages, {i: _voice(1) for i in range(6)}) == ([None] * 6, {})
    # A "speaker" with very little speech (a cough) joins the nearest real one.
    tiny = [(0.0, 20.0), (20.0, 40.0), (40.0, 42.0)]
    assert speakers.label(tiny, {0: _voice(1), 1: _voice(1), 2: _voice(3)})[0] == [None, None, None]


def test_voices_are_remembered_recognized_and_follow_the_dictionary():
    v = list(_voice(5))
    dictionary.update(lambda d: d.add(dictionary.PEOPLE, "Lucía"))
    dictionary.remember_voice("Lucía", v)
    assert dictionary.recognize(list(_voice(5)), speakers.similarity, speakers.RECOGNIZE) == "Lucía"
    assert dictionary.recognize(list(_voice(6)), speakers.similarity, speakers.RECOGNIZE) is None
    dictionary.remember_voice("Lucía", v)
    assert dictionary.voices()["Lucía"]["recordings"] == 2
    dictionary.update(lambda d: (d.add(dictionary.PEOPLE, "Lucía Fernández"), d.merge("Lucía", "Lucía Fernández")))
    assert "Lucía Fernández" in dictionary.voices() and "Lucía" not in dictionary.voices()
    dictionary.update(lambda d: d.remove("Lucía Fernández"))
    assert dictionary.voices() == {}


def test_a_recording_teaches_a_voice_once():
    """Naming again in the same recording replaces its part: one wrong naming, repeated, used to
    become the voice."""
    a, b = list(_voice(1)), list(_voice(2))
    dictionary.remember_voice("Lucía", a)  # learned before parts were kept: one recording's worth
    for _ in range(5):
        dictionary.remember_voice("Lucía", b, "rec-1")
    entry = dictionary.voices()["Lucía"]
    assert entry["recordings"] == 2 and set(entry["parts"]) == {"rec-1"}
    mean = [(x + y) / 2 for x, y in zip(a, b)]
    assert speakers.similarity(entry["voice"], mean) > 0.999
    dictionary.remember_voice("Lucía", a, "rec-1")  # named right this time
    assert speakers.similarity(dictionary.voices()["Lucía"]["voice"], a) > 0.999
    dictionary.forget_voice_part("Lucía", "rec-1")
    entry = dictionary.voices()["Lucía"]
    assert entry["recordings"] == 1 and "parts" not in entry and speakers.similarity(entry["voice"], a) > 0.999
    dictionary.remember_voice("Ana", b, "rec-2")
    dictionary.forget_voice_part("Ana", "rec-2")
    assert "Ana" not in dictionary.voices()  # nothing left to recognize them by


class VoiceEngine(StubEngine):
    labels_speakers = True


def test_worker_labels_speakers_and_suggests_known_voices(tmp_path, monkeypatch):
    lib_ = Library(tmp_path / "data")
    pattern = []
    for _ in range(4):
        pattern += [(15, True), (3, False)]
    rec = importer.import_file(lib_, speechy_wav(tmp_path / "c.wav", pattern)).recording
    # Passages alternate between two voices; the second voice is someone the user named before.
    dictionary.remember_voice("Ana", list(_voice(2)))
    calls = []

    class FakeEmbedder:
        @staticmethod
        def available():
            return True

        def embed(self, samples):
            calls.append(len(samples))
            return _voice(1 if len(calls) % 2 else 2)

    monkeypatch.setattr(speakers, "Embedder", FakeEmbedder)
    rec.request_transcription()
    from echo_app.worker.service import Worker

    Worker(lib_, VoiceEngine()).process(rec)
    t = rec.transcript()
    assert [s["speaker"] for s in t["segments"]] == [1, 2, 1, 2]
    assert all(s["paragraph"] for s in t["segments"])  # each turn is a paragraph
    assert t["speakers"]["count"] == 2 and t["speakers"]["suggested"] == {"2": "Ana"}
    assert len(t["speakers"]["centroids"]["1"]) == 256
    # A monologue recording is not labeled.
    rec.update(speakers_off=True)
    rec.request_transcription()
    Worker(lib_, VoiceEngine()).process(rec)
    assert "speakers" not in rec.transcript()


def _with_speakers(lib_, tmp_path):
    rec = _transcribed(lib_, tmp_path)
    t = json.loads(rec.path("transcript.json").read_text())
    t["segments"][0]["speaker"], t["segments"][1]["speaker"] = 1, 2
    t["speakers"] = {"count": 2, "centroids": {"1": list(_voice(1)), "2": list(_voice(2))}, "suggested": {}}
    rec.path("transcript.json").write_text(json.dumps(t))
    return rec


def test_exports_carry_the_names(lib, tmp_path):
    rec = _with_speakers(lib, tmp_path)
    rec.update(speakers={"1": "Ana"})
    assert export.render_transcript(rec, ".txt") == "Ana: Hola mundo.\n\nSpeaker 2: Segunda parte.\n"
    assert "<v Ana>Hola mundo." in export.render_transcript(rec, ".vtt")
    assert "Speaker 2: Segunda parte." in export.render_transcript(rec, ".srt")
    assert json.loads(export.render_transcript(rec, ".json"))["segments"][0]["speaker"] == "Ana"
    assert "**Ana:** Hola mundo." in export.to_markdown(rec)
    rec.update(speakers_off=True)
    assert export.render_transcript(rec, ".txt") == "Hola mundo.\n\nSegunda parte.\n"


def test_naming_in_the_editor(window, lib, tmp_path):
    rec = _with_speakers(lib, tmp_path)
    window._select(rec.id)
    pump(200)
    tp = window.transcript
    labels = tp.editor.labels
    assert [(t, n) for _p, t, _c, n in labels] == [("Speaker 1", 1), ("Speaker 2", 2)]
    assert "2 speakers" in tp.status.text()
    tp.name_speaker(1, "Ana López")
    assert lib.get(rec.id).meta.speakers == {"1": "Ana López"}
    assert dictionary.load().find("Ana López").kind == dictionary.PEOPLE
    assert "Ana López" in dictionary.voices()
    assert tp.editor.labels[0][1] == "Ana López"
    tp.set_speakers_off(True)
    assert lib.get(rec.id).meta.speakers_off and not tp.editor.labels
    tp.editor.margin.grab()


def test_label_per_track_keeps_sides_apart_and_mic_first():
    passages = [(i * 10.0, i * 10.0 + 9) for i in range(5)]
    embs = {0: _voice(1), 1: _voice(1), 3: _voice(1), 4: _voice(1)}  # one voice; passage 2 is short
    sides = [1, 0, 1, 1, 0]
    labels, centroids = speakers.label(passages, embs, tracks=sides)
    assert labels == [2, 1, 2, 2, 1] and set(centroids) == {1, 2}
    assert speakers.label(passages, embs) == ([None] * 5, {})  # without tracks: one speaker


def test_louder_track():
    rate = 1000
    stereo = np.zeros((4000, 2), np.int16)
    stereo[:2000, 0] = 8000
    stereo[:2000, 1] = 500  # the call faintly in the room's microphone would look like this
    stereo[2000:, 1] = 6000
    assert speakers.louder_track(stereo, [(0, 2), (2, 4), (5, 6)], rate) == [0, 1, 0]
    # The user says a word (loud: the microphone is hotter) inside ten seconds of the call: the
    # passage is still the call's.
    stereo = np.zeros((10000, 2), np.int16)
    stereo[:, 1] = 3000
    stereo[9000:, 0] = 20000
    assert speakers.louder_track(stereo, [(0, 10)], rate) == [1]
    # The user answers while the other side's speakerphone carries their voice back, faintly but
    # for longer: the answer is still the microphone's.
    stereo = np.zeros((14000, 2), np.int16)
    stereo[:10000, 1] = 3000  # the call, at its usual level
    stereo[10000:11000, 0] = 8000
    stereo[10000:11600, 1] = 600
    assert speakers.louder_track(stereo, [(0, 10), (10, 11.6)], rate) == [1, 0]


def _call(lib_, tmp_path, sides=(1, 0, 1, 0)):
    """A call recording: 15 s passages, each on the microphone (0) or the computer audio (1)."""
    import subprocess

    n, gap = 15 * 16000, np.zeros((3 * 16000, 2), np.int16)
    tone = (np.sin(np.arange(n) * 0.1) * 8000).astype(np.int16)
    parts = []
    for side in sides:
        p = np.zeros((n, 2), np.int16)
        p[:, side] = tone
        parts += [p, gap]
    path = tmp_path / "call.wav"
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "s16le", "-ar", "16000", "-ac", "2", "-i", "pipe:0",
                    str(path)], input=np.concatenate(parts).tobytes(), check=True)
    rec = importer.import_file(lib_, path).recording
    rec.update(tracks=["mic", "computer"])
    return rec


def _embedder(monkeypatch, voices):
    """Embeddings in turn from `voices` (seeds), repeating."""
    calls = []

    class Embedder:
        @staticmethod
        def available():
            return True

        def embed(self, samples):
            calls.append(1)
            return _voice(voices[(len(calls) - 1) % len(voices)])

    monkeypatch.setattr(speakers, "Embedder", Embedder)


def _process(lib_, rec):
    from echo_app.worker.service import Worker

    rec.request_transcription()
    Worker(lib_, VoiceEngine()).process(rec)
    return rec.reload().transcript()


def test_worker_labels_a_call_by_track(tmp_path, monkeypatch):
    """Two people with indistinguishable voices: the tracks alone tell the user from the call."""
    lib_ = Library(tmp_path / "data")
    rec = _call(lib_, tmp_path)  # the call speaks first
    _embedder(monkeypatch, [1])
    t = _process(lib_, rec)
    assert [s["speaker"] for s in t["segments"]] == [2, 1, 2, 1]
    assert t["speakers"]["count"] == 2 and t["speakers"]["tracks"] == {"1": 0, "2": 1}
    assert "me" not in t["speakers"] and rec.meta.speakers == {}  # nobody's name is known


def test_call_names_the_user_and_learns_their_voice(tmp_path, monkeypatch):
    from echo_app import settings

    settings.save(settings.Settings(your_name="Sofía"))
    lib_ = Library(tmp_path / "data")
    rec = _call(lib_, tmp_path)
    _embedder(monkeypatch, [2, 1])  # the call is voice 2, the user voice 1
    t = _process(lib_, rec)
    assert t["speakers"]["me"] == 1 and rec.meta.speakers == {"1": "Sofía"}
    assert speakers.similarity(dictionary.voices()["Sofía"]["voice"], _voice(1)) > 0.95


def test_recognized_voice_names_the_user_without_learning_from_it(tmp_path, monkeypatch):
    from echo_app import settings

    settings.save(settings.Settings(your_name="Sofía"))
    dictionary.remember_voice("Sofía", list(_voice(1)))
    lib_ = Library(tmp_path / "data")
    pattern = []
    for _ in range(4):
        pattern += [(15, True), (3, False)]
    rec = importer.import_file(lib_, speechy_wav(tmp_path / "m.wav", pattern)).recording
    _embedder(monkeypatch, [3, 1])  # someone else first, then the user
    t = _process(lib_, rec)
    assert t["speakers"]["me"] == 2 and rec.meta.speakers == {"2": "Sofía"}
    assert dictionary.voices()["Sofía"]["recordings"] == 1  # a match is not folded back in


def test_the_users_names_are_never_replaced(tmp_path, monkeypatch):
    from echo_app import settings

    lib_ = Library(tmp_path / "data")
    rec = _call(lib_, tmp_path)
    _embedder(monkeypatch, [2, 1])
    rec.update(speakers={"1": "Lucía"})  # someone else on the user's microphone, named by the user
    settings.save(settings.Settings(your_name="Sofía"))
    t = _process(lib_, rec)
    assert "me" not in t["speakers"] and rec.meta.speakers == {"1": "Lucía"}
    rec.update(speakers={})
    settings.save(settings.Settings(your_name=""))
    t = _process(lib_, rec)
    assert "me" not in t["speakers"] and rec.meta.speakers == {}  # no name set: nobody is named


def _activity(frames, spans):
    """(frames, 3) activity: local speaker 0 throughout, others where `spans` (speaker, a, b) say."""
    act = np.zeros((frames, 3))
    act[:, 0] = 1.0
    for who, a, b in spans:
        act[a:b, who] = 1.0
    return act


def test_interruptions_from_activity():
    step = speakers.SEG_STEP / 16000
    act = _activity(1000, [(1, 100, 160), (1, 300, 310), (2, 500, 560), (2, 600, 640)])
    spans = speakers.interruptions(act, 10.0)
    # 60 frames (1 s) and the two runs 40 frames apart joined; 10 frames (0.17 s) is too short.
    assert len(spans) == 2
    assert spans[0][0] == pytest.approx(10.0 + 100 * step + speakers.SEG_HALF / 16000)
    assert spans[1][1] == pytest.approx(10.0 + 640 * step + speakers.SEG_HALF / 16000)
    # The main voice is whoever speaks most, whichever local number it has.
    assert speakers.interruptions(act[:, [2, 0, 1]], 0.0) == speakers.interruptions(act, 0.0)
    assert speakers.interruptions(np.zeros((0, 3)), 0.0) == []


def test_local_activity_matches_speakers_across_windows():
    # Each window numbers its speakers afresh: the second voice is local speaker 1 in even
    # windows and 2 in odd ones. Stitched, it is one speaker throughout.
    seen = []

    def window(samples):
        n = (speakers.SEG_WINDOW - 2 * speakers.SEG_HALF) // speakers.SEG_STEP + 1
        act = np.zeros((n, 3), dtype=np.float32)
        act[:, 0] = 1.0
        act[:, 1 + len(seen) % 2] = 1.0
        seen.append(len(samples))
        return act

    act = speakers.local_activity(window, np.zeros(25 * 16000, np.int16))
    assert len(seen) >= 4 and min(seen) > speakers.SEG_WINDOW - speakers.SEG_STEP  # the last one ends on a frame
    assert act.shape[0] == (25 * 16000 - 2 * speakers.SEG_HALF) // speakers.SEG_STEP + 1
    assert (act[:, 0] == 1).all() and ((act[:, 1] == 1) | (act[:, 2] == 1)).all()
    assert (act[:, 1] == 1).all() or (act[:, 2] == 1).all()
    assert speakers.local_activity(window, np.zeros(100, np.int16)).shape == (0, 3)


def test_label_interruptions_take_another_speaker():
    passages = [(0, 20), (20, 21), (21, 40), (40, 60), (60, 60.8), (60.8, 80)]
    embs = {0: _voice(1), 2: _voice(1), 3: _voice(2), 5: _voice(2)}
    interrupting = [False, True, False, False, True, False]
    labels, _ = speakers.label(passages, embs)
    assert labels == [1, 1, 1, 2, 2, 2]  # short passages take a neighbor's speaker
    labels, _ = speakers.label(passages, embs, interrupting=interrupting)
    assert labels == [1, 2, 1, 2, 1, 2]
    # With three speakers, a glimpse of the voice says which one; without, it stays.
    passages3 = passages + [(80, 100)]
    embs3 = {**embs, 6: _voice(3)}
    labels, _ = speakers.label(passages3, embs3, interrupting=interrupting + [False], glimpses={1: _voice(3)})
    assert labels[:2] == [1, 3] and labels[4] == 2
    # An interruption long enough to embed that clustered with the voice around it is moved.
    embs_long = {**embs, 1: _voice(1)}
    assert speakers.label(passages, embs_long, interrupting=interrupting)[0][1] == 2
    # One voice in the recording: no labels, interruptions or not.
    assert speakers.label(passages, {i: _voice(1) for i in (0, 2, 3, 5)}, interrupting=interrupting)[0] == [None] * 6


def test_label_interruptions_stay_on_their_track():
    passages = [(0, 20), (20, 21), (21, 40), (40, 60)]
    embs = {0: _voice(1), 2: _voice(1), 3: _voice(2)}
    # The interruption is on the microphone, where only speaker 1 talks: nobody else to give it to.
    labels, _ = speakers.label(passages, embs, tracks=[0, 0, 0, 1], interrupting=[False, True, False, False])
    assert labels == [1, 1, 1, 2]


def _segmenter(monkeypatch, spans_s):
    """A segmentation model hearing a second local speaker at `spans_s` (seconds, absolute)."""
    calls = []

    class Segmenter:
        @staticmethod
        def available():
            return True

        def window(self, samples):
            calls.append(len(samples))
            n = (speakers.SEG_WINDOW - 2 * speakers.SEG_HALF) // speakers.SEG_STEP + 1
            return np.ones((n, 3), dtype=np.float32) * np.array([1, 0, 0], dtype=np.float32)

    def local_activity(window, samples):
        act = np.zeros(((len(samples) - 2 * speakers.SEG_HALF) // speakers.SEG_STEP + 1, 3))
        act[:, 0] = 1.0
        window(samples)
        return act

    real = speakers.interruptions

    def interruptions(activity, start, min_turn=speakers.MIN_TURN):
        end = start + (len(activity) * speakers.SEG_STEP + speakers.SEG_HALF) / 16000
        return [(a, b) for a, b in spans_s if start <= a < end] + real(activity, start, min_turn)

    monkeypatch.setattr(speakers, "Segmenter", Segmenter)
    monkeypatch.setattr(speakers, "local_activity", local_activity)
    monkeypatch.setattr(speakers, "interruptions", interruptions)
    return calls


def test_worker_cuts_interruptions_before_recognition(tmp_path, monkeypatch):
    lib_ = Library(tmp_path / "data")
    # Two long turns; inside the first, someone else says something short in a pause.
    rec = importer.import_file(lib_, speechy_wav(tmp_path / "i.wav", [(1, False), (20, True), (3, False),
                                                                       (20, True), (1, False)])).recording
    _segmenter(monkeypatch, [(9.0, 10.0)])

    class Embedder:
        @staticmethod
        def available():
            return True

        def embed(self, samples):
            # The second turn (20 s) and the interruption (1 s) are one voice, the rest another.
            return _voice(2 if len(samples) >= 15 * 16000 or len(samples) < 1.5 * 16000 else 1)

    monkeypatch.setattr(speakers, "Embedder", Embedder)
    t = _process(lib_, rec)
    segs = t["segments"]
    bounds = [b for s in segs[:3] for b in (s["start"], s["end"])]
    assert bounds == pytest.approx([1.0, 9.0, 9.0, 10.0, 10.0, 21.0], abs=0.3)  # cuts at the quietest point
    assert [s["speaker"] for s in segs] == [1, 2, 1, 2]
    assert [s["paragraph"] for s in segs] == [True, True, True, True]  # each change of voice
    assert json.loads(rec.path("meta.json").read_text()).get("speakers_off") is not True
    # The voiceprints the window reassigns passages from, glimpses of interruptions included.
    vp = json.loads(rec.path("transcript.voices.json").read_text())
    assert vp["transcript"] == t["created"] and vp["interrupting"] == [1] and set(vp["passages"]) == {"0", "1", "2", "3"}
    rec.path("transcript.relabeled.json").write_text("{}")
    # Marked as a monologue: no segmentation, no cuts.
    calls = _segmenter(monkeypatch, [(9.0, 10.0)])
    rec.update(speakers_off=True)
    t = _process(lib_, rec)
    assert calls == [] and len(t["segments"]) == 2
    assert not rec.path("transcript.voices.json").exists() and not rec.path("transcript.relabeled.json").exists()


def test_a_short_cut_heard_as_gracias_is_dropped(tmp_path, monkeypatch):
    """The model's answer for a fragment it cannot make out is not shown as words."""
    lib_ = Library(tmp_path / "data")
    rec = importer.import_file(lib_, speechy_wav(tmp_path / "g.wav", [(1, False), (20, True), (1, False)])).recording
    _segmenter(monkeypatch, [(9.0, 10.0), (14.0, 15.0)])
    _embedder(monkeypatch, [1, 2])

    class Engine(VoiceEngine):
        def transcribe(self, clips, adapter=True, context=None, language="es"):
            return ["Gracias." if len(c) < 1.5 * 16000 else "Bueno, gracias." for c in clips]

    rec.request_transcription()
    from echo_app.worker.service import Worker

    Worker(lib_, Engine()).process(rec)
    segs = rec.reload().transcript()["segments"]
    short = [s for s in segs if s["end"] - s["start"] < 1.5]
    assert len(short) == 2 and all(s["text"] == "" and s["dropped"] == "Gracias." for s in short)
    assert "Bueno, gracias." in rec.transcript()["text"] and "Gracias." not in rec.transcript()["text"]


def test_resume_keeps_the_cuts_and_old_partials_stay_uncut(tmp_path, monkeypatch):
    from echo_app.worker.service import PARTIAL, Worker

    lib_ = Library(tmp_path / "data")
    rec = importer.import_file(lib_, speechy_wav(tmp_path / "r.wav", [(1, False), (20, True), (1, False)])).recording
    _segmenter(monkeypatch, [(9.0, 10.0)])
    _embedder(monkeypatch, [1, 2])

    class Crash(BaseException):  # a kill, which the worker does not catch
        pass

    def crash(n):
        raise Crash

    rec.request_transcription()
    with pytest.raises(Crash):
        Worker(lib_, VoiceEngine(on_batch=crash)).process(rec)
    partial = json.loads(rec.path(PARTIAL).read_text())
    assert partial["turns"] == [[9.0, 10.0]]
    # Found once: the resumed job asks the segmentation model nothing and cuts the same way.
    calls = _segmenter(monkeypatch, [(3.0, 4.0)])
    Worker(lib_, VoiceEngine()).process(rec)
    assert calls == [] and len(rec.reload().transcript()["segments"]) == 3
    # A partial file from before cuts (results but no turns) is finished as it was planned.
    rec.request_transcription()
    partial = {k: v for k, v in partial.items() if k != "turns"}
    partial["results"] = {"0": {"text": "hecho"}}
    rec.path(PARTIAL).write_text(json.dumps(partial))
    Worker(lib_, VoiceEngine()).process(rec)
    assert [s["text"] for s in rec.reload().transcript()["segments"]] == ["hecho"]


def _tones(spans_by_track, seconds=10.0, rate=4000):
    """(N, 2) call samples: a tone on each track during its (start, end) spans, silence elsewhere."""
    st = np.zeros((int(seconds * rate), 2), dtype=np.int16)
    t = np.arange(len(st)) / rate
    for track, spans in enumerate(spans_by_track):
        for a, b in spans:
            m = (t >= a) & (t < b)
            st[m, track] = (np.sin(t[m] * 2 * np.pi * (180 + 70 * track)) * 3000).astype(np.int16)
    return st


def test_a_call_cuts_where_the_other_side_speaks():
    # The user talks 0-10 s; the call says something at 4-5.5 s, over them, and coughs at 8 s.
    st = _tones([[(0, 10)], [(4, 5.5), (8, 8.2)]])
    assert speakers.track_turns(st, 4000, 0, 10) == pytest.approx([(4.0, 5.5)], abs=0.05)
    assert speakers.track_turns(st, 4000, 0, 10, min_turn=speakers.CALL_MIN_TURN) == pytest.approx([(4.0, 5.5)], abs=0.05)
    assert speakers.track_turns(_tones([[(0, 10)], [(4, 4.8)]]), 4000, 0, 10, min_turn=1.0) == []
    # The piece goes to the call's track even where the user is the louder one.
    sides = speakers.interrupting_sides(st, 4000, [(0, 4), (4, 5.5), (5.5, 10)], [0, 0, 0], [False, True, False])
    assert sides == [0, 1, 0]
    # A change between two people of the call inside the call's turn keeps its own piece.
    assert speakers.split_spans([(4.0, 7.0), (5.0, 6.0)]) == [(4.0, 5.0), (5.0, 6.0), (6.0, 7.0)]
    assert speakers.split_spans([(1.0, 2.0), (3.0, 4.0)]) == [(1.0, 2.0), (3.0, 4.0)]


def test_a_call_recorded_twice_on_one_track_is_one_microphone():
    st = _tones([[(0, 4), (6, 9)], [(4, 6)]])
    assert speakers.tracks_differ(st, 4000)
    same = st.copy()
    same[:, 1] = same[:, 0]
    assert not speakers.tracks_differ(same, 4000)
