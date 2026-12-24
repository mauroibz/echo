"""Real-model smoke test. Opt-in: ECHO_MODEL_TESTS=1 (needs the GPU profile and downloaded models)."""

import os
import shutil
import subprocess

import numpy as np
import pytest

pytestmark = pytest.mark.skipif(os.environ.get("ECHO_MODEL_TESTS") != "1" or not shutil.which("espeak-ng"),
                                reason="set ECHO_MODEL_TESTS=1 (and install espeak-ng) to run the real model")

SENTENCE = ("Hola, me llamo Mauro y estoy probando la transcripción. "
            "Mañana tengo una reunión con el equipo de Surus.")


def speech(tmp_path):
    wav = tmp_path / "s.wav"
    subprocess.run(["espeak-ng", "-v", "es", "-s", "150", "-w", str(wav), SENTENCE], check=True)
    raw = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", str(wav), "-f", "s16le", "-ac", "1", "-ar", "16000",
                          "pipe:1"], capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.int16)


@pytest.mark.parametrize("use_gpu", [True, False], ids=["gpu", "processor"])
def test_engine_transcribes_spanish(tmp_path, real_models, use_gpu):
    from echo_app import models
    from echo_app.worker.asr import Engine

    e = Engine(use_gpu=use_gpu)
    clip = speech(tmp_path)
    (text, flags, logprob), = e.transcribe_flagged([clip])
    assert e.ref is (models.LARGE if e.device == "cuda" else models.SMALL)
    assert "Mauro" in text and "reunión" in text and text.endswith(".") and flags == [] and -0.5 < logprob < 0
    # Known names must never cost speech.
    names = ["Mauro", "Surus", "Oihane", "Quimey", "Huaira", "Valparaíso", "Kubernetes", "Salvatierra"]
    assert len(e.transcribe([clip], names=names)[0].split()) >= len(text.split())
    assert e.transcribe([np.zeros(16000 * 5, np.int16)], names=names)[0] == ""  # nothing said, nothing written
    regions = e.speech_regions(np.concatenate([np.zeros(16000 * 2, np.int16), clip, np.zeros(16000 * 2, np.int16)]))
    assert len(regions) >= 1 and regions[0][0] >= 1.5
