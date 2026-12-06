"""Тесты меню «Справка»: окно «О приложении» и обращение в поддержку."""

import os
import zipfile
from datetime import date, datetime, timedelta
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PyQt5.QtWidgets import QApplication

from internal_correspondence import __version__
from internal_correspondence.core.constants import dir_name
from internal_correspondence.core.database import DatabaseManager
from internal_correspondence.core.settings import AppSettings, SettingsManager
from internal_correspondence.gui import help_dialogs
from internal_correspondence.gui.application import MainWindow
from internal_correspondence.gui.help_dialogs import AboutDialog, SupportDialog
from internal_correspondence.services.support_service import (
    SupportRequest,
    build_support_archive,
    collect_log_files,
    support_index,
)
from internal_correspondence.utils.string_resources import STRINGS


@pytest.fixture(scope="module")
def qt_app() -> QApplication:
    """Единственный QApplication для оконных тестов."""
    return QApplication.instance() or QApplication([])


@pytest.fixture()
def window_env(tmp_path: Path):
    """База данных и настройки во временном каталоге."""
    db = DatabaseManager(f"sqlite:///{tmp_path / 'ui.db'}")
    db.create_tables()
    manager = SettingsManager(tmp_path)
    settings = AppSettings(
        db_url=f"sqlite:///{tmp_path / 'ui.db'}",
        storage_path=str(tmp_path / "storage"),
        branch_id="BR-001",
    )
    yield settings, db, manager
    db.close()


def _write_logs(logs_dir: Path, today: date, days: int) -> None:
    """Создаёт текущий журнал и архивные копии за ``days`` дней."""
    logs_dir.mkdir(parents=True, exist_ok=True)
    (logs_dir / "app.log").write_text("текущий\n", encoding="utf-8")
    for offset in range(1, days + 1):
        day = today - timedelta(days=offset)
        (logs_dir / f"app.log.{day.isoformat()}").write_text(
            f"журнал {day}\n", encoding="utf-8"
        )


def test_support_index_uses_branch_code_and_role() -> None:
    """Индекс — код филиала, для головного офиса — роль."""
    assert support_index("BR-001") == "BR-001"
    assert support_index(" 11/2 ") == "11_2"
    assert support_index("", "head_office") == "head_office"
    assert support_index(None, "") == "unknown"


def test_collect_log_files_keeps_current_and_five_previous_days(
    tmp_path: Path,
) -> None:
    """Журналы: текущий и пять предшествующих дней, старые — первыми."""
    today = date(2026, 12, 6)
    logs_dir = tmp_path / "Logs"
    _write_logs(logs_dir, today, days=8)
    (logs_dir / "app.log.не-дата").write_text("мусор", encoding="utf-8")
    (logs_dir / "other.log").write_text("чужой", encoding="utf-8")

    files = collect_log_files(logs_dir, days=5, today=today)

    names = [path.name for path in files]
    assert names[0] == "app.log.2026-12-01"
    assert names[-1] == "app.log"
    assert len(names) == 6
    assert "app.log.2026-11-30" not in names
    assert "app.log.не-дата" not in names


def test_build_support_archive_contains_text_screenshots_and_logs(
    tmp_path: Path,
) -> None:
    """Архив содержит текст обращения, скриншоты и журналы."""
    today = datetime(2026, 12, 6, 10, 30)
    storage = tmp_path / "storage"
    logs_dir = tmp_path / "Logs"
    _write_logs(logs_dir, today.date(), days=2)
    screenshot = tmp_path / "shot.png"
    screenshot.write_bytes(b"\x89PNG\r\n\x1a\n")

    request = SupportRequest(
        index="BR-001",
        message="Не открывается карточка материала",
        screenshots=(screenshot, tmp_path / "missing.png"),
        app_version=__version__,
        role_label="BR-001 — Филиал",
        sender="tester",
    )
    archive_path = build_support_archive(
        storage, request, logs_dir=logs_dir, created_at=today
    )

    assert archive_path == (
        storage / dir_name("export") / dir_name("support") / "bag_BR-001.zip"
    )
    assert archive_path.is_file()

    with zipfile.ZipFile(archive_path) as archive:
        names = archive.namelist()
        assert "учет-BR-001-ошибки.txt" in names
        assert f"{dir_name('screenshots')}/shot.png" in names
        assert f"{dir_name('archive_logs')}/app.log" in names
        assert not any("missing" in name for name in names)
        text = archive.read("учет-BR-001-ошибки.txt").decode("utf-8")

    assert "Не открывается карточка материала" in text
    assert STRINGS.support_contact_phone_value in text
    assert __version__ in text
    assert "tester" in text


def test_build_support_archive_overwrites_same_name(tmp_path: Path) -> None:
    """Повторное обращение перезаписывает архив с тем же именем."""
    storage = tmp_path / "storage"
    first = build_support_archive(
        storage,
        SupportRequest(index="BR-001", message="первое"),
        logs_dir=None,
    )
    second = build_support_archive(
        storage,
        SupportRequest(index="BR-001", message="второе"),
        logs_dir=None,
    )

    assert first == second
    with zipfile.ZipFile(second) as archive:
        text = archive.read("учет-BR-001-ошибки.txt").decode("utf-8")
    assert "второе" in text
    assert "первое" not in text


def test_about_dialog_shows_name_version_and_manufacturer(
    qt_app: QApplication,
) -> None:
    """Окно «О приложении» выводит название, версию и изготовителя."""
    dialog = AboutDialog()
    try:
        assert dialog.windowTitle() == STRINGS.dialog_about_title
        assert dialog.title_label.text() == STRINGS.app_title
        assert __version__ in dialog.version_label.text()
        assert STRINGS.about_manufacturer_name in dialog.manufacturer_label.text()
        assert not dialog.background.isNull()

        dialog.show()
        qt_app.processEvents()
        assert not dialog.grab().isNull()
    finally:
        dialog.close()


def test_support_dialog_builds_archive_and_opens_folder(
    qt_app: QApplication, tmp_path: Path, monkeypatch
) -> None:
    """Кнопка «Сформировать обращение» сохраняет архив и открывает папку."""
    opened: list = []
    messages: list = []

    class _DesktopStub:
        @staticmethod
        def openUrl(url) -> bool:  # noqa: N802 — имя из API Qt
            opened.append(Path(url.toLocalFile()))
            return True

    class _MessageBoxStub:
        @staticmethod
        def information(*args, **kwargs) -> None:
            messages.append(("information", args))

        @staticmethod
        def warning(*args, **kwargs) -> None:
            messages.append(("warning", args))

        @staticmethod
        def critical(*args, **kwargs) -> None:
            messages.append(("critical", args))

    monkeypatch.setattr(help_dialogs, "QDesktopServices", _DesktopStub)
    monkeypatch.setattr(help_dialogs, "QMessageBox", _MessageBoxStub)

    logs_dir = tmp_path / "Logs"
    _write_logs(logs_dir, date.today(), days=1)
    screenshot = tmp_path / "screen.png"
    screenshot.write_bytes(b"\x89PNG\r\n\x1a\n")

    dialog = SupportDialog(
        storage_root=tmp_path / "storage",
        index="BR-001",
        logs_dir=logs_dir,
        role_label="BR-001 — Филиал",
        sender="tester",
    )
    try:
        assert dialog.attachments_hint.isVisibleTo(dialog)
        assert dialog.add_screenshot(screenshot)
        assert not dialog.attachments_hint.isVisibleTo(dialog)
        assert dialog.screenshot_paths() == [screenshot]
        assert not dialog.add_screenshot(screenshot)

        with pytest.raises(ValueError):
            dialog.build_request()

        dialog.message_edit.setPlainText("  Ошибка при сохранении  ")
        archive_path = dialog.create_request()

        assert archive_path is not None
        assert archive_path.name == "bag_BR-001.zip"
        assert opened == [archive_path.parent]
        assert messages and messages[0][0] == "information"
        assert dialog.result() == SupportDialog.Accepted

        with zipfile.ZipFile(archive_path) as archive:
            text = archive.read("учет-BR-001-ошибки.txt").decode("utf-8")
        assert "Ошибка при сохранении" in text
    finally:
        dialog.close()


def test_help_menu_contains_support_and_about(
    qt_app: QApplication, window_env, monkeypatch
) -> None:
    """В меню «Справка» два пункта, меню идёт сразу после «Вид»."""
    settings, db, manager = window_env
    window = MainWindow(settings, db, manager)
    try:
        menu_titles = [action.text() for action in window.menuBar().actions()]
        assert menu_titles[-2:] == [STRINGS.menu_view, STRINGS.menu_help]

        assert window.help_menu.title() == STRINGS.menu_help
        actions = window.help_menu.actions()
        assert [action.text() for action in actions] == [
            STRINGS.menu_support,
            STRINGS.menu_about,
        ]

        calls: list = []

        class _DialogStub:
            def __init__(self, *args, **kwargs) -> None:
                calls.append((args, kwargs))

            def exec_(self) -> int:
                return 0

        monkeypatch.setattr(
            "internal_correspondence.gui.application.AboutDialog", _DialogStub
        )
        monkeypatch.setattr(
            "internal_correspondence.gui.application.SupportDialog", _DialogStub
        )

        window.about_action.trigger()
        window.support_action.trigger()

        assert len(calls) == 2
        support_kwargs = calls[1][1]
        assert support_kwargs["index"] == "BR-001"
        assert support_kwargs["logs_dir"] == window.app_dir / "Logs"
        assert support_kwargs["parent"] is window
    finally:
        window.close()
        window.deleteLater()
