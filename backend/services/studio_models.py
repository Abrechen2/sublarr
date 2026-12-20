"""Explicit, single-provider drafts. No library writes or implicit provider fallback."""

import os
import re
from functools import lru_cache
from pathlib import Path
from threading import BoundedSemaphore

from translation import get_translation_manager
from translation.dialogue import copied_dialogue
from whisper import get_whisper_manager

speech_slot = BoundedSemaphore(1)
translation_slot = BoundedSemaphore(2)


def options():
    from whisper.faster_whisper_backend import HAS_FASTER_WHISPER

    speech = []
    translators = []
    if HAS_FASTER_WHISPER:
        root = Path("/opt/studio/models")
        if root.is_dir():
            for path in sorted(root.iterdir()):
                if (path / "model.bin").is_file() and (path / "tokenizer.json").is_file():
                    speech.append(
                        dict(id="local:" + path.name, name="Whisper · " + path.name, local=True)
                    )
    for item in get_whisper_manager().get_all_backends():
        if not item["configured"] or (item["name"] == "faster_whisper" and not HAS_FASTER_WHISPER):
            continue
        speech.append(
            dict(id=item["name"], name=item["display_name"], local=item["name"] == "faster_whisper")
        )
    models = os.environ.get("STUDIO_OLLAMA_MODELS", "")
    for model in dict.fromkeys(m.strip() for m in models.split(",") if m.strip()):
        translators.append(
            dict(id="ollama:" + model, name="Ollama · " + model, local=True, limit=8)
        )
    for item in get_translation_manager().get_all_backends():
        if not item["configured"] or (item["name"] == "ollama" and models):
            continue
        limit = (item["max_batch_size"] or 8) if item["supports_batch"] else 1
        translators.append(
            dict(
                id=item["name"],
                name=item["display_name"],
                local=item["is_local"],
                limit=min(8, limit),
            )
        )
    return {"speech": speech, "translation": translators}


@lru_cache(maxsize=1)
def _local(name, vad):
    from whisper.faster_whisper_backend import FasterWhisperBackend

    return FasterWhisperBackend(
        model_size=str(Path("/opt/studio/models") / name),
        device="cpu",
        compute_type="int8",
        vad_filter=str(vad),
    )


def speech_backend(name, vad=True):
    if name.startswith("local:"):
        return _local(name.split(":", 1)[1], vad)
    return get_whisper_manager().get_backend(name)


def translate(name, lines, source, target, before, after, glossary=None):
    manager = get_translation_manager()
    if name.startswith("ollama:"):
        from translation.ollama import OllamaBackend

        config = manager.backend_config("ollama").copy()
        config["model"] = name.split(":", 1)[1]
        if url := os.environ.get("STUDIO_OLLAMA_URL"):
            config["url"] = url
        if target == "de" and source != "en" and not config.get("system_prompt"):
            config["system_prompt"] = (
                "Übersetze die Dialoge in natürliches, knappes Deutsch. "
                "Behalte Eigennamen und Zeilennummern. Keine Erklärungen."
            )
        backend = OllamaBackend(**config)
    else:
        backend = manager.get_backend(name)
    if backend is None:
        raise RuntimeError("Unavailable translator")
    answer = backend.translate_batch(
        lines,
        source,
        target,
        lookback=before,
        lookahead=after,
        **({"glossary_entries": glossary} if glossary else {}),
    )
    if not answer.success or len(answer.translated_lines) != len(lines):
        raise RuntimeError("Incomplete response")
    from subtitle_script import script_mismatch

    draft = []
    for original, value in zip(lines, answer.translated_lines, strict=True):
        if (
            not isinstance(value, str)
            or not value.strip()
            or len(value) > 4000
            or re.search(r"[{}\\\x00]|<[^>]+>", value)
        ):
            raise RuntimeError("Unexpected markup")
        text = " ".join(value.split())
        review = text.casefold() == original.strip().casefold() or copied_dialogue(
            original, text, source, target
        )
        review = review or script_mismatch(text, target, min_letters=20) is not None
        draft.append({"text": text, "review": review})
    return draft
