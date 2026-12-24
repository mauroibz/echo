"""The model stuck repeating itself: never kept from a retry, cut down and marked when it stays."""

import numpy as np

from echo_app.worker import asr


def _engine(answers):
    """An engine whose model answers in turn from `answers` (text, log-probability) per call."""
    eng = asr.Engine.__new__(asr.Engine)
    calls = []

    def batch(clips, names=(), language="es", beams=1, detect=False):
        calls.append(len(clips))
        return [answers[min(len(calls) - 1, len(answers) - 1)]] * len(clips)

    eng._transcribe_batch = batch
    return eng, calls


def test_loops_are_recognized():
    assert asr.looping("Esto es para. " + "para. " * 39 + "para.")
    assert asr.looping("Y, y, y, y, y, y, y, y, y, y,")
    for real in ("Sí, sí, sí.", "No, no, no, no.", "Dale, dale, dale.", "Por favor, por ejemplo, por lo tanto."):
        assert not asr.looping(real)
    assert asr.unloop("Esto es para. " + "para. " * 39 + "para.") == "Esto es para. para. para."


def test_phrase_loops_and_impossible_word_rates():
    # A whole phrase over and over, ending in a name from the context sentence (invented here).
    phrase = "El informe queda para Tomás, " * 9 + "el informe queda para T"
    assert asr.looping(phrase) and asr.runaway(phrase, 2.6)
    assert asr.unloop(phrase).count("para Tomás") == 2
    for real in ("Lo mando hoy, lo mando hoy, lo mando hoy.",  # three times can be speech
                 "Este es el plano del primer piso. Este otro es del segundo. ¿Y el tercero dónde está?"):
        assert not asr.looping(real) and not asr.runaway(real, 4.0)
    names = "Tomás, Inés, Rodrigo, Lucía, Paula, Martín, Sofía, Julián, Carla, Bruno, Elena, Andrés"
    assert not asr.looping(names) and asr.runaway(names, 0.6)  # twelve names in 0.6 s: not heard
    assert not asr.runaway(names, 3.0)


def test_a_phrase_loop_is_retried():
    clip = np.zeros(int(16000 * 2.6), dtype=np.int16)
    loop = "El informe queda para Tomás, " * 9
    eng, calls = _engine([(loop, -0.10), ("Ayer cerramos la compra de los equipos.", -0.2)])
    (text, flags, _lp), = eng.transcribe_flagged([clip])
    assert text == "Ayer cerramos la compra de los equipos." and flags == ["retried"]


def test_a_retry_into_a_loop_is_not_kept():
    clip = np.zeros(16000 * 20, dtype=np.int16)
    # Unsure, then a retry that is more confident but loops: the first text stays.
    eng, _ = _engine([("Y en este caso lo vemos la semana que viene, con todos", -1.13),
                      ("Y, y, y, y, y, y, y, y, y, y, y, y, y, y,", -0.69)])
    (text, flags, lp), = eng.transcribe_flagged([clip])
    assert text.startswith("Y en este caso") and lp == -1.13 and "retried" not in flags


def test_a_loop_is_retried_and_if_it_stays_cut_down_and_marked():
    clip = np.zeros(16000 * 5, dtype=np.int16)
    loop = "Bueno, sigamos. Esto es para. " + "para. " * 39
    eng, calls = _engine([(loop, -0.22), ("Bueno, sigamos. Esto es para el lunes.", -0.2)])
    (text, flags, _lp), = eng.transcribe_flagged([clip])
    assert text == "Bueno, sigamos. Esto es para el lunes." and flags == ["retried"]
    eng, calls = _engine([(loop, -0.22)])
    (text, flags, _lp), = eng.transcribe_flagged([clip])
    assert text == "Bueno, sigamos. Esto es para. para." and flags == ["loop"] and len(calls) == 3
