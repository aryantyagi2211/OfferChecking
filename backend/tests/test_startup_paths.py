import logging

from backend.extractor import _load_demo_fallbacks


def test_missing_demo_fallback_file_disables_only_preset_fallbacks(tmp_path, caplog):
    missing_file = tmp_path / "missing-demo-fallbacks.json"

    with caplog.at_level(logging.WARNING):
        assert _load_demo_fallbacks(missing_file) == []

    assert "preset extraction fallbacks are disabled" in caplog.text
