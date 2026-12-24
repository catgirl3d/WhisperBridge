from whisperbridge.core.config import Settings


def test_ocr_enabled_reads_environment_override(monkeypatch):
    monkeypatch.setenv("OCR_ENABLED", "0")
    assert Settings().ocr_enabled is False

    monkeypatch.setenv("OCR_ENABLED", "1")
    assert Settings().ocr_enabled is True
