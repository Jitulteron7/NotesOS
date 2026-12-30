import pytest


@pytest.fixture(autouse=True)
def _no_saved_key(monkeypatch):
    """Tests never read or write the real Keychain or ~/.notesos/anthropic-key."""
    from notesos import keys

    store: dict = {}
    monkeypatch.setattr(keys, "saved_key", lambda company="anthropic": store.get("key" if company == "anthropic" else company))
    monkeypatch.setattr(keys, "save_key", lambda key, company="anthropic": store.__setitem__(
        "key" if company == "anthropic" else company, key))
    monkeypatch.setattr(keys, "forget_key", lambda company="anthropic": store.pop("key" if company == "anthropic" else company, None))
    keys.pending.clear()
    return store
