"""Pinned model revisions. Changing a revision is a deliberate, reviewed edit."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from . import features


@dataclass(frozen=True)
class ModelRef:
    repo: str
    revision: str
    required: tuple[str, ...]  # files that must be present in the snapshot
    approx_bytes: int
    # Only data files: never the repos' Python code, assets or demos.
    allow: tuple[str, ...] = ("*.json", "*.safetensors", "tokenizer.model")


_ASR_FILES = ("config.json", "generation_config.json", "model.safetensors", "processor_config.json",
              "chat_template.jinja", "tokenizer.json", "tokenizer_config.json", "special_tokens_map.json",
              "alignment_tokenizer/tokenizer.json", "alignment_tokenizer/tokenizer_config.json")
# Speech recognition (Apache-2.0, neither needs an account). The large model runs on the GPU; the
# small one, a quarter of its size, on the processor, where the large one is too slow. They answer
# alike: over three hours of meetings the small one differs from the large one in 8 % of the words.
LARGE = ModelRef(
    repo="CohereLabs/cohere-transcribe-2.0",
    revision="e7a14c47621a0b2f905fe22e42f601ac0e218201",
    required=_ASR_FILES,
    approx_bytes=4_300_000_000,
    allow=_ASR_FILES,
)
SMALL = ModelRef(
    repo="CohereLabs/cohere-transcribe-2.0-nano",
    revision="d99838e261282b5198596c33d7a106ca66230ff0",
    required=_ASR_FILES,
    approx_bytes=916_000_000,
    allow=_ASR_FILES,
)
# Speaker embeddings for labeling who speaks (WeSpeaker ResNet34 trained on VoxCeleb, Apache-2.0),
# run on the processor with onnxruntime. Optional: transcription works without it.
SPEAKER = ModelRef(
    repo="Wespeaker/wespeaker-voxceleb-resnet34",
    revision="ff1ac5bca8ef11e90662b879aa923979e0bd277b",
    required=("voxceleb_resnet34.onnx",),
    approx_bytes=26_534_127,
    allow=("voxceleb_resnet34.onnx", "config.yaml"),
)
# Speaker segmentation for finding where someone else speaks inside a passage (pyannote's
# segmentation-3.0, MIT, as exported to ONNX by onnx-community; the original repository is gated,
# this export is not), run on the processor with onnxruntime. Optional like SPEAKER.
SEGMENTATION = ModelRef(
    repo="onnx-community/pyannote-segmentation-3.0",
    revision="733a93b6473d019a773298e08cefa686894b1854",
    required=("onnx/model.onnx",),
    approx_bytes=5_986_908,
    allow=("onnx/model.onnx", "config.json"),
)
OPTIONAL = (SPEAKER, SEGMENTATION)

# Languages the models transcribe (transformers' cohere_asr_v2 LANGUAGES); tests/test_languages.py
# checks that this copy matches the installed processor. Kept here so the window, which never
# imports torch or transformers, can list them.
PROCESSOR_LANGUAGES = ("ar", "de", "el", "en", "es", "fr", "it", "ja", "ko", "nl", "pl", "pt", "vi", "zh")
LANGUAGE_NAMES = {"es": "Spanish", "en": "English", "pt": "Portuguese", "fr": "French", "it": "Italian",
                  "de": "German", "nl": "Dutch", "pl": "Polish", "el": "Greek", "ar": "Arabic", "ja": "Japanese",
                  "ko": "Korean", "zh": "Chinese", "vi": "Vietnamese"}
DEFAULT_LANGUAGE = "es"


def hf_home() -> Path:
    return Path(os.environ.get("HF_HOME") or Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "huggingface")


def snapshot_dir(ref: ModelRef) -> Path:
    hub = Path(os.environ.get("HF_HUB_CACHE") or hf_home() / "hub")
    return hub / ("models--" + ref.repo.replace("/", "--")) / "snapshots" / ref.revision


def is_cached(ref: ModelRef) -> bool:
    d = snapshot_dir(ref)
    return all((d / f).exists() for f in ref.required)


def needed() -> tuple[ModelRef, ...]:
    """What transcribing takes here. A GPU profile has the small model too: the worker falls back to
    the processor when another program holds the GPU's memory, or when the card is too old."""
    return (SMALL,) if features.compute_profile() == features.CPU else (LARGE, SMALL)


def all_cached() -> bool:
    return all(is_cached(r) for r in needed())


def download_size() -> str:
    """Size of the recognition models still to download, as text ("5.2 GB")."""
    total = sum(r.approx_bytes for r in needed() if not is_cached(r))
    return f"{total / 1e9:.1f} GB" if total >= 1e9 else f"{round(total / 1e6)} MB"


def speaker_cached() -> bool:
    """Both speaker models are downloaded (the welcome screen and doctor offer the rest)."""
    return all(is_cached(r) for r in OPTIONAL)


def speaker_download_mb() -> int:
    """Size of the speaker models still to download, in MB."""
    return round(sum(r.approx_bytes for r in OPTIONAL if not is_cached(r)) / 1e6)


def missing() -> list[ModelRef]:
    return [r for r in (*needed(), *OPTIONAL) if not is_cached(r)]


def download(progress=None, refs=None) -> None:
    """Download the pinned snapshots that are missing. Requires a transcription profile."""
    os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
    from huggingface_hub import snapshot_download

    for ref in refs if refs is not None else missing():
        if progress:
            progress(f"Downloading {ref.repo}")
        snapshot_download(ref.repo, revision=ref.revision, allow_patterns=list(ref.allow), token=False)


def supported_languages() -> list[str]:
    """Language codes the models can transcribe, Spanish first, then by name."""
    return sorted(PROCESSOR_LANGUAGES, key=lambda c: (c != DEFAULT_LANGUAGE, language_name(c)))


def language_name(code: str) -> str:
    return LANGUAGE_NAMES.get(code, code)
