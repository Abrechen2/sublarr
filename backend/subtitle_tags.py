"""Path-safe subtitle language tags. Preserve script, region and variant subtags."""

import re

# Common BCP 47 forms, excluding extensions, private-use and grandfathered tags.
TAG = re.compile(
    r"[a-z]{2,3}(?:-[a-z]{4})?(?:-(?:[a-z]{2}|[0-9]{3}))?"
    r"(?:-(?:[a-z0-9]{5,8}|[0-9][a-z0-9]{3}))*",
    re.ASCII | re.IGNORECASE,
)


def valid_tag(value):
    return isinstance(value, str) and len(value) <= 63 and TAG.fullmatch(value) is not None
