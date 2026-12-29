"""Translate Bazarr language items into Sublarr's profile-wide preferences."""

import ast
import re

from config_language_data import language_name, normalize_language_code

GROUP_NOTE = (
    "Grouped alternatives become a single language list. Review the search order and cutoff."
)
VARIANT_NOTE = "Forced and SDH preferences apply to the entire profile. Mixed variants need review."
FILTER_NOTE = "Some profile filters have no direct equivalent. Review audio and release filters."
SKIP_NOTE = "A profile with missing or invalid languages was skipped."


def _terms(value, warnings):
    if not value:
        return []
    # Bazarr writes str(list), including single quotes and apostrophes.
    try:
        if isinstance(value, str) and len(value) <= 8192:
            value = ast.literal_eval(value)
        if isinstance(value, list) and all(isinstance(t, str) for t in value):
            return value
    except (ValueError, SyntaxError, RecursionError):
        pass
    warnings.append(FILTER_NOTE)
    return []


def _yes(value):
    return str(value).strip().lower() in ("true", "1", "yes")


def _code(item):
    lang = item.get("language")
    if not isinstance(lang, str) or not re.fullmatch(r"[a-zA-Z]{2,3}(?:-[a-zA-Z0-9]{2,8})*", lang):
        return ""
    return normalize_language_code(lang)


def _cutoff(profile, items, warnings):
    cutoff = profile.get("cutoff")
    if cutoff in ("", None, 0, "0"):
        return ""
    if "groups" in profile:
        candidates = [
            item
            for group in profile["groups"]
            if str(group.get("id")) == str(cutoff)
            for item in group["items"]
        ]
    else:
        candidates = [i for i in items if str(i.get("id")) == str(cutoff)]
    if len(candidates) == 1 and not _yes(candidates[0].get("forced")):
        return _code(candidates[0])
    warnings.append("A cutoff with multiple choices or a forced track needs manual setup.")
    return ""


def profile_fields(profile, warnings):
    items = profile.get("languages") or []
    name = profile.get("name")
    if not name or not items or not all(_code(i) for i in items):
        warnings.append(SKIP_NOTE)
        return None
    if "groups" in profile:
        warnings.append(GROUP_NOTE)
    langs = list(dict.fromkeys(_code(i) for i in items))
    forced = [i for i in items if _yes(i.get("forced"))]
    full = [i for i in items if not _yes(i.get("forced"))]
    hi = [str(i.get("hi", "False")).lower() for i in full or forced]
    hearing = "include"
    if all(v == "excluded" for v in hi):
        hearing = "exclude"
    elif all(_yes(v) for v in hi):
        hearing = "only"
    elif any(_yes(v) for v in hi):
        hearing = "prefer"
    if (
        len(set(hi)) > 1
        or (forced and set(map(_code, forced)) != set(langs))
        or (full and set(map(_code, full)) != set(langs))
    ):
        warnings.append(VARIANT_NOTE)
    if any(_yes(i.get("audio_only_include")) for i in items):
        warnings.append(FILTER_NOTE)
    return dict(
        name=name,
        source_lang="en",
        source_name="English",
        target_langs=langs,
        target_names=[language_name(code) for code in langs],
        forced_preference="separate" if forced else "disabled",
        forced_scoring="only" if not full else "include",
        download_full=bool(full),
        hi_preference=hearing,
        cutoff_language=_cutoff(profile, items, warnings),
        audio_exclude_languages=list(
            dict.fromkeys(_code(i) for i in full if _yes(i.get("audio_exclude")))
        ),
        must_contain=_terms(profile.get("must_contain"), warnings),
        must_not_contain=_terms(profile.get("must_not_contain"), warnings),
    )


def same_profile(existing, fields):
    keys = {"source_lang": "source_language", "target_langs": "target_languages"}
    return all(
        existing.get(keys.get(k, k)) == v
        for k, v in fields.items()
        if k not in ("source_name", "target_names")
    )
