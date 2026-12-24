"""Parts of the engine and the model list that need neither torch nor a model."""

from types import SimpleNamespace

from echo_app import features, models
from echo_app.worker import asr


class Pieces:
    """A tokenizer that writes one token per letter pair."""

    def encode(self, word, add_special_tokens=False):
        return [word[i:i + 2] for i in range(0, len(word), 2)]


def test_the_push_follows_a_names_spelling():
    table = asr.bias_table(Pieces(), ["Huaira", "Huanca", "Ana"], 4.0)
    assert table[()] == {"Hu": 2.0}  # half on the first piece, which ordinary words share
    assert table[("Hu",)] == {"ai": 4.0, "an": 4.0} and table[("Hu", "ai")] == {"ra": 4.0}
    assert ("An",) not in table  # two pieces: a word the model can spell


def test_processor_number_format():
    torch = lambda **caps: SimpleNamespace(float32="f32", bfloat16="bf16",  # noqa: E731
                                           cpu=SimpleNamespace(get_capabilities=lambda: caps))
    assert asr.cpu_dtype(torch(avx512_bf16=True)) == "bf16" and asr.cpu_dtype(torch(amx_bf16=True)) == "bf16"
    assert asr.cpu_dtype(torch(avx2=True)) == "f32"
    assert asr.cpu_dtype(SimpleNamespace(float32="f32", cpu=SimpleNamespace())) == "f32"


def test_a_processor_profile_downloads_only_the_small_model(monkeypatch):
    monkeypatch.setattr(models, "is_cached", lambda ref: False)
    monkeypatch.setattr(features, "compute_profile", lambda: features.CPU)
    assert models.needed() == (models.SMALL,) and models.download_size() == "916 MB"
    monkeypatch.setattr(features, "compute_profile", lambda: features.CUDA)
    assert models.needed() == (models.LARGE, models.SMALL) and models.download_size() == "5.2 GB"
