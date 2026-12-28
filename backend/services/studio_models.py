"""Explicit, single-provider drafts. No library writes or implicit provider fallback."""

import gc
import os
import re
from pathlib import Path
from threading import BoundedSemaphore

from services import studio_profiles as presets
from services.studio_targets import destination, translation_target
from translation import get_translation_manager
from translation.dialogue import copied_dialogue
from whisper import get_whisper_manager

speech_slot = BoundedSemaphore(1)
translation_slot = presets.Capacity()


def options():
    from db.config import read_snapshot

    with read_snapshot():
        return _options()


def _options():
    from translator._helpers import _is_whisper_enabled
    from whisper.faster_whisper_backend import HAS_FASTER_WHISPER

    settings = presets.settings()
    threads, batch, _ = presets.limits(settings)
    speech = []
    manager = get_translation_manager()
    translators = []
    enabled = _is_whisper_enabled()
    if enabled and HAS_FASTER_WHISPER:
        root = Path("/opt/studio/models")
        if root.is_dir():
            for path in sorted(root.iterdir()):
                if (path / "model.bin").is_file() and (path / "tokenizer.json").is_file():
                    speech.append(
                        dict(
                            id="local:" + path.name,
                            name="Whisper · " + path.name,
                            local=True,
                            word_timestamps=True,
                            blocked=insufficient_memory(path.name),
                        )
                    )
    for item in get_whisper_manager().get_all_backends() if enabled else ():
        if not item["configured"] or (item["name"] == "faster_whisper" and not HAS_FASTER_WHISPER):
            continue
        config = get_whisper_manager().backend_config(item["name"])
        routing = (
            dict(
                local=True,
                word_timestamps=True,
                blocked=insufficient_memory(config.get("model_size") or "medium"),
            )
            if item["name"] == "faster_whisper"
            else destination(config.get("endpoint", "http://subgen:9000"))
        )
        speech.append(dict(id=item["name"], name=item["display_name"], **routing))
    models = os.environ.get("STUDIO_OLLAMA_MODELS", "")
    ollama_url = os.environ.get("STUDIO_OLLAMA_URL") or manager.backend_config("ollama").get(
        "url", "http://localhost:11434"
    )
    for model in dict.fromkeys(m.strip() for m in models.split(",") if m.strip()):
        translators.append(
            dict(
                id="ollama:" + model,
                name="Ollama · " + model,
                limit=min(8, batch),
                **destination(ollama_url),
            )
        )
    for item in get_translation_manager().get_all_backends():
        if not item["configured"]:
            continue
        config = manager.backend_config(item["name"])
        model_name = config.get("model") or (
            "mistral-large-latest" if item["name"] == "mistral" else ""
        )
        limit = (item["max_batch_size"] or 8) if item["supports_batch"] else 1
        routing = translation_target(item["name"], config)
        for row in settings["profiles"]:
            if row["provider"] == item["name"]:
                translators.append(
                    dict(
                        id=presets.identifier(row),
                        name=f"{row['label']} · {row['provider']} · {row['model']}",
                        limit=min(batch, limit),
                        **routing,
                    )
                )
        if item["name"] == "ollama" and models:
            continue
        translators.append(
            dict(
                id=item["name"],
                name=item["display_name"] + (f" · {model_name}" if model_name else ""),
                **translation_target(item["name"], config),
                limit=min(batch, limit),
            )
        )
    speech.sort(key=lambda x: (x.get("blocked", False), threads == 1 and x["id"] != "local:tiny"))
    from services.studio_review import supported

    for translator in translators:
        translator["reviewer"] = supported(translator["id"])
    return {"speech": speech, "translation": translators, "whisper_enabled": enabled}


# The Studio speech semaphore serializes selection and inference. Releasing
# the previous backend before loading the next avoids a double memory peak.
_active = None


def insufficient_memory(name):
    if name in ("tiny", "tiny.en"):
        return False
    try:
        limit = int(Path("/sys/fs/cgroup/memory.max").read_text().strip())
    except (ValueError, OSError):
        return False
    return limit < 1536 * 1024**2


def _local(name, vad):
    global _active
    from whisper.faster_whisper_backend import FasterWhisperBackend

    if insufficient_memory(name):
        raise MemoryError("Not enough memory for this Whisper model")
    path = str(Path("/opt/studio/models") / name)
    threads = presets.limits()[0]
    if _active is not None and (
        _active.config["model_size"] != path or _active.config.get("cpu_threads") != str(threads)
    ):
        _active = None
        gc.collect()
    if _active is None:
        _active = FasterWhisperBackend(
            model_size=path, cpu_threads=str(threads), device="cpu", compute_type="int8"
        )
    _active.config["vad_filter"] = str(vad).lower()
    return _active


def speech_backend(name, vad=True):
    if name.startswith("local:"):
        return _local(name.split(":", 1)[1], vad)
    return get_whisper_manager().get_backend(name)


def translator(name, source=None, target=None):
    manager = get_translation_manager()
    name, model = presets.resolve(name)
    if model:
        backend = manager.for_model(name, model)
    elif name.startswith("ollama:"):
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
    return backend


def translate(name, lines, source, target, before, after, glossary=None):
    backend = translator(name, source, target)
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
