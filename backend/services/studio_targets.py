"""Non-secret routing information for Studio and its per-request confirmation."""

import ipaddress
from urllib.parse import urlsplit


def destination(url):
    try:
        parts = urlsplit(url or "")
        if parts.scheme not in ("http", "https") or not parts.hostname or "\\" in parts.netloc:
            return dict(local=False, destination="unknownHost", host="")
        host = parts.hostname.encode("idna").decode("ascii").lower()
        port = parts.port
    except (ValueError, UnicodeError):
        return dict(local=False, destination="unknownHost", host="")
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        ip = None
    if host == "localhost" or ip and ip.is_loopback:
        kind = "localHost"
    elif ip:
        kind = "cloudHost" if ip.is_global else "networkHost"
    elif "." not in host or host.endswith(".local"):
        kind = "networkHost"
    else:
        kind = "cloudHost"
    label = f"[{host}]" if ":" in host else host
    if port:
        label += f":{port}"
    return dict(local=kind == "localHost", destination=kind, host=label)


def translation_target(name, config):
    if name == "ollama":
        return destination(config.get("url", "http://localhost:11434"))
    if name == "openai_compat":
        return destination(config.get("base_url", "https://api.openai.com/v1"))
    if name == "libretranslate":
        return destination(config.get("url", "http://libretranslate:5000"))
    # SDK-managed services may use regional or subscription-specific endpoints.
    return dict(local=False, destination="cloudHost", host="")


def approved(item, body):
    if item.get("local") is True:
        return True
    if item.get("local") is not False or not all(
        isinstance(item.get(key), str) for key in ("id", "name", "destination", "host")
    ):
        return False
    return body.get("approved_target") == [
        item["id"],
        item["name"],
        item["destination"],
        item["host"],
    ]
