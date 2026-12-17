"""Logging is configured once, honours LOG_LEVEL, and can emit JSON lines."""

import io
import json
import logging

import pytest

from logging_config import configure_logging


@pytest.fixture(autouse=True)
def restore_logging():
    root = logging.getLogger()
    handlers, level = root.handlers[:], root.level
    server_state = {
        name: (
            logging.getLogger(name).handlers[:],
            logging.getLogger(name).level,
            logging.getLogger(name).propagate,
        )
        for name in ("uvicorn", "uvicorn.error", "uvicorn.access",
                     "gunicorn.error", "gunicorn.access")
    }
    yield
    root.handlers, root.level = handlers, level
    for name, (saved_handlers, saved_level, propagate) in server_state.items():
        logger = logging.getLogger(name)
        logger.handlers, logger.level, logger.propagate = (
            saved_handlers, saved_level, propagate,
        )


def test_json_record_parses_with_expected_fields(monkeypatch):
    monkeypatch.setenv("LOG_FORMAT", "json")
    monkeypatch.setenv("LOG_LEVEL", "DEBUG")
    stream = io.StringIO()
    configure_logging(stream=stream)

    logging.getLogger("cartiq.test").info(
        "crawl finished", extra={"domain": "example.com"}
    )

    record = json.loads(stream.getvalue())
    assert record["level"] == "INFO"
    assert record["logger"] == "cartiq.test"
    assert record["message"] == "crawl finished"
    assert record["process"]
    assert record["domain"] == "example.com"  # extra= fields are kept
    assert record["timestamp"].endswith("Z")  # ISO 8601 UTC


def test_json_record_includes_exc_info(monkeypatch):
    monkeypatch.setenv("LOG_FORMAT", "json")
    stream = io.StringIO()
    configure_logging(stream=stream)

    try:
        raise ValueError("boom")
    except ValueError:
        logging.getLogger("cartiq.test").exception("crawl failed")

    record = json.loads(stream.getvalue())
    assert "ValueError: boom" in record["exc_info"]


def test_log_level_env_is_honoured(monkeypatch):
    monkeypatch.setenv("LOG_LEVEL", "WARNING")
    monkeypatch.delenv("LOG_FORMAT", raising=False)
    stream = io.StringIO()
    configure_logging(stream=stream)

    logger = logging.getLogger("cartiq.test")
    logger.info("should not appear")
    logger.warning("should appear")

    output = stream.getvalue()
    assert "should not appear" not in output
    assert "should appear" in output


def test_text_is_the_default_format(monkeypatch):
    monkeypatch.delenv("LOG_FORMAT", raising=False)
    monkeypatch.delenv("LOG_LEVEL", raising=False)
    stream = io.StringIO()
    configure_logging(stream=stream)

    logging.getLogger("cartiq.test").info("hello")

    output = stream.getvalue()
    assert "cartiq.test - INFO - hello" in output
    with pytest.raises(json.JSONDecodeError):
        json.loads(output)


def test_reconfiguring_does_not_stack_handlers(monkeypatch):
    monkeypatch.setenv("LOG_FORMAT", "json")
    configure_logging(stream=io.StringIO())
    stream = io.StringIO()
    configure_logging(stream=stream)

    logging.getLogger("cartiq.test").info("once")

    assert len(stream.getvalue().strip().splitlines()) == 1
