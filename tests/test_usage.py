from src import usage


def test_quota_counts_and_releases(tmp_path, monkeypatch):
    monkeypatch.setattr(usage, "_PATH", tmp_path / "u.json")
    monkeypatch.setattr(usage, "LIMIT", 2)
    assert usage.try_reserve() and usage.try_reserve()
    assert not usage.try_reserve()
    usage.release()
    assert usage.remaining() == 1 and usage.try_reserve()
