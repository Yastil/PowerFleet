"""Shared fixtures. Every test here runs against tests/fake_openai.py: no key, no network."""
import pytest

from tests import fake_openai


@pytest.fixture(scope="session")
def fake_openai_url():
    return fake_openai.start_in_thread()


@pytest.fixture()
def openai_mock(fake_openai_url, monkeypatch):
    """Point Aura at the mock, pin the reference date, and start with a clean call log."""
    monkeypatch.setenv("AURA_OPENAI_BASE_URL", fake_openai_url)
    monkeypatch.setenv("AURA_REFERENCE_DATE", "2026-03-12")
    fake_openai.calls.clear()
    fake_openai.overrides.clear()
    yield fake_openai
    fake_openai.overrides.clear()


@pytest.fixture(scope="session")
def aura():
    from aura.graph import Aura

    return Aura()
