"""Every redirect hop is checked like the first URL (code check 2026-11-05, N-2)."""

from unittest.mock import MagicMock, patch

import pytest

from security_utils import get_with_checked_redirects


def _resp(status, location=None):
    r = MagicMock()
    r.is_redirect = status in (301, 302, 303, 307, 308)
    r.status_code = status
    r.headers = {"Location": location} if location else {}
    return r


def test_a_redirect_to_a_blocked_host_is_refused():
    hops = [_resp(302, "http://169.254.169.254/latest/meta-data/")]
    with patch("requests.get", side_effect=hops) as get, pytest.raises(ValueError):
        get_with_checked_redirects("https://github.com/x.zip", timeout=5)
    assert get.call_count == 1
    assert get.call_args.kwargs["allow_redirects"] is False


def test_an_https_only_fetch_refuses_a_downgrade():
    hops = [_resp(302, "http://example.com/x.zip")]
    with patch("requests.get", side_effect=hops), pytest.raises(ValueError):
        get_with_checked_redirects("https://example.com/x.zip", https_only=True, timeout=5)


def test_allowed_redirects_are_followed():
    final = _resp(200)
    hops = [_resp(302, "/releases/x.zip"), final]
    with (
        patch("security_utils.validate_service_url", return_value=(True, None)),
        patch("requests.get", side_effect=hops) as get,
    ):
        assert get_with_checked_redirects("https://github.com/a", timeout=5) is final
    assert get.call_args.args[0] == "https://github.com/releases/x.zip"


def test_a_redirect_loop_ends():
    with (
        patch("security_utils.validate_service_url", return_value=(True, None)),
        patch("requests.get", return_value=_resp(302, "https://github.com/a")),
        pytest.raises(ValueError, match="Too many redirects"),
    ):
        get_with_checked_redirects("https://github.com/a", timeout=5)


# --- session / loopback / first-hop options (Forgejo #77) ---


def test_a_session_call_refuses_a_redirect_to_a_blocked_host():
    session = MagicMock()
    session.get.return_value = _resp(302, "http://169.254.169.254/latest/meta-data/")
    with pytest.raises(ValueError):
        get_with_checked_redirects(
            "http://192.168.1.10:8989/api/v3/series",
            session=session,
            check_first_hop=False,
            timeout=5,
        )
    assert session.get.call_count == 1
    assert session.get.call_args.kwargs["allow_redirects"] is False


def test_a_session_call_keeps_a_same_host_http_to_https_redirect():
    final = _resp(200)
    session = MagicMock()
    session.get.side_effect = [_resp(301, "https://192.168.1.10:8989/api/v3/series"), final]
    assert (
        get_with_checked_redirects(
            "http://192.168.1.10:8989/api/v3/series",
            session=session,
            check_first_hop=False,
            timeout=5,
        )
        is final
    )
    assert session.get.call_args.args[0] == "https://192.168.1.10:8989/api/v3/series"


def test_a_session_call_never_follows_to_another_host():
    """The session carries the API key; it must not be sent to a second host."""
    session = MagicMock()
    session.get.return_value = _resp(302, "http://192.168.1.99/steal")
    with pytest.raises(ValueError, match="another host or port"):
        get_with_checked_redirects(
            "http://192.168.1.10:8989/x", session=session, check_first_hop=False, timeout=5
        )
    assert session.get.call_count == 1


def test_loopback_is_allowed_only_for_the_configured_host():
    final = _resp(200)
    hops = [_resp(302, "https://127.0.0.1:11434/api/tags"), final]
    with patch("requests.get", side_effect=hops):
        assert (
            get_with_checked_redirects("http://127.0.0.1:11434/api/tags", allow_loopback=True)
            is final
        )
    with (
        patch("requests.get", return_value=_resp(302, "http://127.0.0.1:9/")),
        pytest.raises(ValueError),
    ):
        get_with_checked_redirects("http://192.168.1.10:11434/api/tags", allow_loopback=True)


def test_a_redirect_without_location_is_returned_not_crashed_on():
    resp = _resp(302)
    with patch("requests.get", return_value=resp):
        assert get_with_checked_redirects("http://192.168.1.10/x") is resp


def test_sonarr_get_does_not_follow_a_redirect_to_the_metadata_host():
    from sonarr_client import SonarrClient

    client = SonarrClient("http://192.168.1.10:8989", "key")
    client.session.get = MagicMock(return_value=_resp(302, "http://169.254.169.254/"))
    with patch("sonarr_client.time.sleep"):
        assert client._get("/series") is None
    assert all(
        c.args[0].startswith("http://192.168.1.10") for c in client.session.get.call_args_list
    )


def test_ollama_health_refuses_a_redirect_to_the_metadata_host():
    from ollama_client import check_ollama_health

    with patch("requests.get", return_value=_resp(302, "http://169.254.169.254/")) as get:
        ok, _msg = check_ollama_health("http://127.0.0.1:11434", "m")
    assert ok is False
    assert get.call_count == 1


def test_ollama_health_follows_http_to_https_on_the_same_host():
    from ollama_client import check_ollama_health

    final = _resp(200)
    final.json.return_value = {"models": [{"name": "m:latest"}]}
    hops = [_resp(301, "https://127.0.0.1:11434/api/tags"), final]
    with patch("requests.get", side_effect=hops):
        ok, _msg = check_ollama_health("http://127.0.0.1:11434", "m")
    assert ok is True


def _redirect_to(location):
    from unittest.mock import MagicMock

    resp = MagicMock()
    resp.is_redirect = True
    resp.headers = {"Location": location}
    return resp


def _final():
    from unittest.mock import MagicMock

    resp = MagicMock()
    resp.is_redirect = False
    resp.headers = {}
    return resp


def test_a_redirect_to_another_port_of_the_same_host_is_refused_for_loopback():
    """Same host name is not the same service: 127.0.0.1:5000 -> 127.0.0.1:6379."""
    from unittest.mock import patch

    from security_utils import get_with_checked_redirects

    with (
        patch("requests.get", side_effect=[_redirect_to("http://127.0.0.1:6379/"), _final()]),
        pytest.raises(ValueError),
    ):
        get_with_checked_redirects("http://127.0.0.1:5000/x", allow_loopback=True)


def test_a_session_never_carries_its_headers_to_another_port():
    from unittest.mock import MagicMock

    from security_utils import get_with_checked_redirects

    session = MagicMock()
    session.get.side_effect = [_redirect_to("http://sonarr.lan:9999/"), _final()]
    with pytest.raises(ValueError):
        get_with_checked_redirects(
            "http://sonarr.lan:8989/api", session=session, check_first_hop=False
        )


@pytest.mark.parametrize(
    "start,target",
    [
        ("http://127.0.0.1:8989/x", "https://127.0.0.1:8989/x"),
        ("http://127.0.0.1/x", "https://127.0.0.1/x"),
        ("http://127.0.0.1:8989/x", "http://127.0.0.1:8989/y"),
    ],
)
def test_the_http_to_https_upgrade_on_the_same_host_still_works(start, target):
    from unittest.mock import patch

    from security_utils import get_with_checked_redirects

    with patch("requests.get", side_effect=[_redirect_to(target), _final()]) as get:
        get_with_checked_redirects(start, allow_loopback=True)
    assert get.call_count == 2


@pytest.mark.parametrize(
    "location",
    [
        "http://127.0.0.1:5000\\@169.254.169.254/",
        "http://169.254.169.254\\.127.0.0.1/",
        "http://user@169.254.169.254/",
        "http://127.0.0.1:5000/a b",
        "http://127.0.0.1:5000/\r\nX: y",
    ],
)
def test_a_url_the_two_parsers_could_read_differently_is_refused(location):
    """urlparse and urllib3 (what requests uses) must not disagree about host or port."""
    with (
        patch("requests.get", side_effect=[_redirect_to(location), _final()]),
        pytest.raises(ValueError),
    ):
        get_with_checked_redirects("http://127.0.0.1:5000/x", allow_loopback=True)


def test_an_ordinary_redirect_target_is_not_affected():
    with patch(
        "requests.get", side_effect=[_redirect_to("http://127.0.0.1:5000/y?a=1#frag"), _final()]
    ) as get:
        get_with_checked_redirects("http://127.0.0.1:5000/x", allow_loopback=True)
    assert get.call_count == 2


def test_query_params_go_out_on_the_first_hop_only():
    """Review 5 #11: the Location already carries the query the server wants; sending
    ``params`` again duplicated it (and leaked it to the redirect target)."""
    final = _resp(200)
    hops = [_resp(302, "/v2/search?q=show&page=1"), final]
    with (
        patch("security_utils.validate_service_url", return_value=(True, None)),
        patch("requests.get", side_effect=hops) as get,
    ):
        result = get_with_checked_redirects(
            "https://example.com/search", params={"q": "show"}, timeout=5
        )
    assert result is final
    first, second = get.call_args_list
    assert first.kwargs["params"] == {"q": "show"}
    assert "params" not in second.kwargs
    assert second.args[0] == "https://example.com/v2/search?q=show&page=1"
    assert second.kwargs["timeout"] == 5
