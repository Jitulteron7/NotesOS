import pytest


@pytest.fixture(autouse=True)
def _no_saved_key(monkeypatch):
    """Tests never read or write the real Keychain or ~/.notesos/anthropic-key."""
    from notesos import keys

    store: dict = {}
    monkeypatch.setattr(keys, "saved_key", lambda: store.get("key"))
    monkeypatch.setattr(keys, "save_key", lambda key: store.__setitem__("key", key))
    monkeypatch.setattr(keys, "forget_key", lambda: store.pop("key", None))
    return store
