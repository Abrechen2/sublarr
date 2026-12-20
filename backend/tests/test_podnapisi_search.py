from unittest.mock import Mock

import pytest

from providers.base import ProviderError, ProviderRateLimitError, VideoQuery
from providers.error_classification import classify_provider_error
from providers.podnapisi import PodnapisiProvider


@pytest.fixture
def provider():
    instance = PodnapisiProvider()
    instance.session = Mock()
    return instance


def test_dns_failure_reaches_provider_health(provider):
    provider.session.get.side_effect = OSError("[Errno -2] Name or service not known")
    with pytest.raises(ProviderError) as error:
        provider.search(VideoQuery(title="Example"))
    assert classify_provider_error(error.value) == "network"


@pytest.mark.parametrize(
    ("status", "data", "error"),
    [(429, b"", ProviderRateLimitError), (503, b"", ProviderError), (200, b"bad", ProviderError)],
)
def test_failed_response_is_not_a_miss(provider, status, data, error):
    provider.session.get.return_value = Mock(status_code=status, content=data)
    with pytest.raises(error):
        provider.search(VideoQuery(title="Example"))


def test_real_miss(provider):
    provider.session.get.return_value = Mock(status_code=200, content=b"<results/>")
    assert provider.search(VideoQuery(title="Example")) == []
