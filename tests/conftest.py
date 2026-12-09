"""Safety net for the whole suite: tests never read a real key and never touch the network."""
import pytest
import requests

import streamlit as st

from engine import llm, places


@pytest.fixture(autouse=True)
def no_real_ai(monkeypatch):
    monkeypatch.setattr(llm, "get_api_key", lambda: None)
    monkeypatch.setattr(places, "get_places_key", lambda: None)
    st.cache_resource.clear()     # the shared review cache must not leak between tests

    def blocked(*args, **kwargs):
        raise AssertionError("A test tried to make a real network call. Inject a fake instead.")

    monkeypatch.setattr(requests, "post", blocked)
    monkeypatch.setattr(requests, "get", blocked)
    llm.GUARD.__init__()          # fresh quota state for every test
