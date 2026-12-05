"""Настройка логирования приложения."""

import logging
import sys
import threading
from logging.handlers import TimedRotatingFileHandler
from pathlib import Path
from types import TracebackType
from typing import Optional, Type

from internal_correspondence.core.constants import LOGS_DIR


class _ClassAwareFormatter(logging.Formatter):
    """Форматтер, подставляющий в запись имя класса, вызвавшего логирование.

    Имя класса определяется по стеку вызовов: ищется кадр, из которого
    было вызвано логирование, и анализируются его локальные переменные
    ``self``/``cls``. Для вызовов вне класса подставляется прочерк.
    """

    def format(self, record: logging.LogRecord) -> str:
        record.classname = self._resolve_class_name(record)
        return super().format(record)

    @staticmethod
    def _resolve_class_name(record: logging.LogRecord) -> str:
        frame = sys._getframe()
        try:
            while frame is not None:
                if (
                    frame.f_code.co_filename == record.pathname
                    and frame.f_code.co_name == record.funcName
                ):
                    self_obj = frame.f_locals.get("self")
                    if self_obj is not None:
                        return type(self_obj).__name__
                    cls_obj = frame.f_locals.get("cls")
                    if isinstance(cls_obj, type):
                        return cls_obj.__name__
                    return "-"
                frame = frame.f_back
        finally:
            del frame
        return "-"


def configure_logging(
    app_dir: Path,
    level: int = logging.DEBUG,
    log_to_stderr: bool = True,
) -> logging.Logger:
    """Настраивает логирование в файл с ежедневной ротацией и опционально в stderr.

    Args:
        app_dir: Корневой каталог приложения.
        level: Уровень логирования.
        log_to_stderr: Выводить ли логи также в stderr.

    Returns:
        Корневой логгер приложения.
    """
    logs_dir = app_dir / LOGS_DIR
    logs_dir.mkdir(parents=True, exist_ok=True)

    log_file = logs_dir / "app.log"

    formatter = _ClassAwareFormatter(
        fmt="%(asctime)s [%(levelname)s] %(module)s|%(classname)s|%(funcName)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    root_logger = logging.getLogger("internal_correspondence")
    root_logger.setLevel(level)
    for handler in root_logger.handlers[:]:
        root_logger.removeHandler(handler)
        handler.close()

    # Файловый обработчик с ежедневной ротацией и хранением 30 дней
    file_handler = TimedRotatingFileHandler(
        filename=log_file,
        when="midnight",
        interval=1,
        backupCount=30,
        encoding="utf-8",
    )
    file_handler.setLevel(level)
    file_handler.setFormatter(formatter)
    root_logger.addHandler(file_handler)

    if log_to_stderr:
        stderr_handler = logging.StreamHandler(sys.stderr)
        stderr_handler.setLevel(level)
        stderr_handler.setFormatter(formatter)
        root_logger.addHandler(stderr_handler)

    return root_logger


def install_exception_logging() -> None:
    """Перехватывает необработанные исключения основного и фоновых потоков."""
    previous_hook = sys.excepthook
    if not getattr(previous_hook, "_internal_correspondence_hook", False):

        def _log_unhandled_exception(
            exc_type: Type[BaseException],
            exc_value: BaseException,
            exc_traceback: Optional[TracebackType],
        ) -> None:
            if issubclass(exc_type, KeyboardInterrupt):
                previous_hook(exc_type, exc_value, exc_traceback)
                return
            get_logger("unhandled").critical(
                "Необработанное исключение в основном потоке",
                exc_info=(exc_type, exc_value, exc_traceback),
            )
            previous_hook(exc_type, exc_value, exc_traceback)

        _log_unhandled_exception._internal_correspondence_hook = True  # type: ignore[attr-defined]
        sys.excepthook = _log_unhandled_exception

    previous_thread_hook = threading.excepthook
    if not getattr(previous_thread_hook, "_internal_correspondence_hook", False):

        def _log_thread_exception(args: threading.ExceptHookArgs) -> None:
            thread_name = args.thread.name if args.thread is not None else "неизвестный"
            get_logger("unhandled").critical(
                "Необработанное исключение в потоке %s",
                thread_name,
                exc_info=(args.exc_type, args.exc_value, args.exc_traceback),
            )
            previous_thread_hook(args)

        _log_thread_exception._internal_correspondence_hook = True  # type: ignore[attr-defined]
        threading.excepthook = _log_thread_exception


def get_logger(name: Optional[str] = None) -> logging.Logger:
    """Возвращает именованный логгер приложения."""
    full_name = "internal_correspondence"
    if name:
        full_name = f"{full_name}.{name}"
    return logging.getLogger(full_name)
