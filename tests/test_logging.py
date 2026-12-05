"""Тесты диагностического логирования приложения."""

import logging
import sys
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from internal_correspondence.core.constants import LOGS_DIR, Role
from internal_correspondence.core.database import DatabaseManager
from internal_correspondence.core.logging_config import (
    configure_logging,
    get_logger,
    install_exception_logging,
)
from internal_correspondence.gui import exchange_dialogs
from internal_correspondence.gui.exchange_dialogs import ExportWorker, ImportWorker


class _LoggedComponent:
    def write(self) -> None:
        get_logger("test").info("диагностическое сообщение")


def test_configure_logging_writes_formatted_file(tmp_path: Path) -> None:
    root_logger = configure_logging(
        tmp_path,
        level=logging.INFO,
        log_to_stderr=False,
    )
    try:
        _LoggedComponent().write()
        for handler in root_logger.handlers:
            handler.flush()

        log_text = (tmp_path / LOGS_DIR / "app.log").read_text(encoding="utf-8")
        assert "test_logging|_LoggedComponent|write: диагностическое сообщение" in log_text
    finally:
        for handler in root_logger.handlers[:]:
            root_logger.removeHandler(handler)
            handler.close()


def test_exception_hooks_log_traceback_and_delegate(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    previous_calls = []
    monkeypatch.setattr(
        sys,
        "excepthook",
        lambda exc_type, exc_value, exc_traceback: previous_calls.append(
            (exc_type, exc_value, exc_traceback)
        ),
    )
    thread_calls = []
    monkeypatch.setattr(threading, "excepthook", thread_calls.append)
    caplog.set_level(logging.CRITICAL, logger="internal_correspondence.unhandled")

    install_exception_logging()
    main_hook = sys.excepthook
    install_exception_logging()
    assert sys.excepthook is main_hook

    try:
        raise RuntimeError("main boom")
    except RuntimeError as error:
        main_hook(type(error), error, error.__traceback__)
        args = SimpleNamespace(
            exc_type=type(error),
            exc_value=error,
            exc_traceback=error.__traceback__,
            thread=SimpleNamespace(name="support-worker"),
        )
        threading.excepthook(args)

    assert len(previous_calls) == 1
    assert len(thread_calls) == 1
    messages = [record.getMessage() for record in caplog.records]
    assert "Необработанное исключение в основном потоке" in messages
    assert "Необработанное исключение в потоке support-worker" in messages
    assert all(record.exc_info is not None for record in caplog.records)
    assert all(record.exc_info[1].args == ("main boom",) for record in caplog.records)


def test_keyboard_interrupt_is_not_logged_as_crash(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    previous_calls = []
    monkeypatch.setattr(
        sys,
        "excepthook",
        lambda exc_type, exc_value, exc_traceback: previous_calls.append(exc_value),
    )
    monkeypatch.setattr(threading, "excepthook", lambda args: None)
    caplog.set_level(logging.CRITICAL, logger="internal_correspondence.unhandled")

    install_exception_logging()
    error = KeyboardInterrupt()
    sys.excepthook(type(error), error, None)

    assert previous_calls == [error]
    assert caplog.records == []


def test_database_logging_hides_password(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.INFO, logger="internal_correspondence.database"):
        manager = DatabaseManager("postgresql://operator:secret@localhost/correspondence")
        manager.close()

    assert "secret" not in caplog.text
    assert "operator:***@localhost" in caplog.text


class _Session:
    def __init__(self) -> None:
        self.rolled_back = False
        self.closed = False

    def rollback(self) -> None:
        self.rolled_back = True

    def close(self) -> None:
        self.closed = True


class _DatabaseManager:
    def __init__(self) -> None:
        self.session = _Session()

    def get_session(self) -> _Session:
        return self.session


class _BrokenService:
    def __init__(self, *args, **kwargs) -> None:
        raise RuntimeError("worker boom")


def test_export_worker_logs_original_traceback(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    tmp_path: Path,
) -> None:
    monkeypatch.setattr(exchange_dialogs, "ExportService", _BrokenService)
    manager = _DatabaseManager()
    worker = ExportWorker(
        manager,
        tmp_path,
        retention_days=30,
        role=Role.BRANCH.value,
        branch_id="F1",
    )
    failures = []
    worker.failed.connect(failures.append)
    caplog.set_level(logging.ERROR, logger="internal_correspondence.exchange_dialogs")

    worker.run()

    assert failures == ["worker boom"]
    assert manager.session.rolled_back
    assert manager.session.closed
    record = caplog.records[-1]
    assert "Ошибка фонового экспорта" in record.getMessage()
    assert record.exc_info is not None
    assert str(record.exc_info[1]) == "worker boom"


def test_import_worker_logs_original_traceback(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    tmp_path: Path,
) -> None:
    monkeypatch.setattr(exchange_dialogs, "ImportService", _BrokenService)
    manager = _DatabaseManager()
    worker = ImportWorker(
        manager,
        tmp_path,
        Role.HEAD_OFFICE.value,
        None,
        tmp_path / "incoming.zip",
        set(),
        [],
    )
    failures = []
    worker.failed.connect(failures.append)
    caplog.set_level(logging.ERROR, logger="internal_correspondence.exchange_dialogs")

    worker.run()

    assert failures == ["worker boom"]
    assert manager.session.rolled_back
    assert manager.session.closed
    record = caplog.records[-1]
    assert "Ошибка фонового импорта" in record.getMessage()
    assert record.exc_info is not None
    assert str(record.exc_info[1]) == "worker boom"
