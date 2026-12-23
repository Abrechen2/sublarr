"""Namespace automatic memory lookups without exposing credentials or altering stored text."""

import json
from contextlib import contextmanager
from contextvars import ContextVar

_scope = ContextVar("translation_memory_scope", default="")


@contextmanager
def memory_scope(manager, chain, glossary, series):
    profiles = []
    for name in chain or ():
        cfg = manager.backend_config(name)
        profiles.append(
            (
                name,
                {
                    key: cfg.get(key)
                    for key in ("model", "url", "base_url", "system_prompt")
                    if isinstance(cfg.get(key), str)
                },
            )
        )
    identity = json.dumps([profiles, glossary, series], sort_keys=True, default=str)
    token = _scope.set(identity)
    try:
        yield
    finally:
        _scope.reset(token)


def scoped_text(text):
    scope = _scope.get()
    return f"{scope}\0{text}" if scope else text
