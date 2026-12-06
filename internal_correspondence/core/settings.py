"""Управление настройками приложения через INI-файл."""

import configparser
import os
import sys
from dataclasses import dataclass, fields
from pathlib import Path
from typing import Optional

from internal_correspondence.core.constants import (
    CONFIG_FILE_NAME,
    DEFAULT_CHANGES_RETENTION_DAYS,
    Role,
)


@dataclass
class AppSettings:
    """Настройки приложения, сохраняемые в INI-файле."""

    # База данных
    db_url: str = "sqlite:///internal_correspondence.db"

    # Файловое хранилище
    storage_path: str = ""

    # Роль
    role: str = Role.BRANCH.value

    # Идентификатор филиала (для роли branch)
    branch_id: str = ""

    # Язык интерфейса
    language: str = "ru"

    # Тема оформления (light/dark)
    theme: str = "light"

    # Геометрия главного окна (QByteArray.saveGeometry в Base64)
    window_geometry: str = ""

    # Ширины колонок таблиц документов (числа через запятую) — устаревший
    # формат, читается только если нет полной раскладки (см. ниже)
    material_column_widths: str = ""
    telegram_column_widths: str = ""

    # Раскладка колонок таблиц документов: «имя:ширина:видимость» через
    # запятую в визуальном порядке (порядок, ширина и видимость колонок)
    material_columns_layout: str = ""
    telegram_columns_layout: str = ""

    # Сортировка таблиц документов: «колонка» (по возрастанию) или
    # «колонка:desc» (по убыванию); пусто — сортировка не задана
    material_sort: str = ""
    telegram_sort: str = ""

    # Применённые фильтры таблиц документов (JSON, см. gui/filter_model)
    material_filters: str = ""
    telegram_filters: str = ""

    # Таблица режима «Управление задачами»: раскладка колонок, сортировка
    # (тот же формат) и фильтры
    task_columns_layout: str = ""
    task_sort: str = ""
    task_filters: str = ""

    # Панель прикреплённых файлов: видимость, область закрепления,
    # плавающее окно и его геометрия (см. gui/application.py)
    files_dock_visible: str = "true"
    files_dock_area: str = ""
    files_dock_floating: str = "false"
    files_dock_geometry: str = ""

    # Панель файлов последнего импорта: те же поля. Видимость хранит выбор
    # оператора; фактический показ дополнительно ограничен вкладкой «Дашборд»
    # и ролью головного офиса (см. gui/application.py)
    imported_files_dock_visible: str = "true"
    imported_files_dock_area: str = ""
    imported_files_dock_floating: str = "false"
    imported_files_dock_geometry: str = ""

    # Состояние вкладки дашборда: true — скрыта, false — показана.
    dashboard_hidden: str = "false"

    # Геометрия диалогов редактирования документов (QByteArray.saveGeometry
    # в Base64); запоминается при закрытии диалога, в INI попадает при
    # завершении работы программы (см. gui/document_dialogs.py)
    material_dialog_geometry: str = ""
    telegram_dialog_geometry: str = ""

    # Срок хранения записей Change (в днях); <= 0 — бессрочно
    changes_retention_days: int = DEFAULT_CHANGES_RETENTION_DAYS

    # Формула коэффициента эффективности элемента ОШС (см. core/efficiency.py):
    # веса оценок (JSON «код значения -> вес»), учёт неоценённых документов,
    # собственная формула среднего балла (пусто — стандартное среднее
    # взвешенное) и пороги цветовой подсветки; пустые значения — умолчания
    efficiency_weights: str = ""
    efficiency_count_unevaluated: str = "false"
    efficiency_formula: str = ""
    efficiency_threshold_low: str = "1.0"
    efficiency_threshold_high: str = "2.0"

    def storage_path_obj(self) -> Path:
        """Возвращает путь к файловому хранилищу."""
        if self.storage_path:
            return Path(self.storage_path)
        return Path(self.default_storage_root())

    @staticmethod
    def default_storage_root() -> str:
        """Возвращает корневую директорию хранилища по умолчанию."""
        if os.name == "nt":
            return os.path.dirname(os.path.abspath(sys.argv[0]))
        return os.path.expanduser("~")


class SettingsManager:
    """Чтение и запись настроек приложения."""

    def __init__(self, app_dir: Optional[Path] = None) -> None:
        self.app_dir = app_dir or Path(os.path.dirname(os.path.abspath(__file__))).parent.parent
        self.config_path = self.app_dir / CONFIG_FILE_NAME
        # strict=False: ручная правка INI с продублированными ключами
        # не должна ронять запуск приложения (побеждает последнее значение)
        self._config = configparser.ConfigParser(strict=False)

    @property
    def exists(self) -> bool:
        """Проверяет существование INI-файла настроек."""
        return self.config_path.exists()

    def load(self) -> AppSettings:
        """Загружает настройки из INI-файла."""
        settings = AppSettings()
        if not self.exists:
            return settings

        self._config.read(self.config_path, encoding="utf-8")
        section = "Application"
        if not self._config.has_section(section):
            return settings

        for fld in fields(settings):
            if self._config.has_option(section, fld.name):
                value = self._config.get(section, fld.name)
                # pylint: disable=protected-access
                setattr(settings, fld.name, value)
        return settings

    def save(self, settings: AppSettings) -> None:
        """Сохраняет настройки в INI-файл."""
        self._config.clear()
        section = "Application"
        self._config.add_section(section)
        for fld in fields(settings):
            value = getattr(settings, fld.name)
            self._config.set(section, fld.name, str(value))

        with open(self.config_path, "w", encoding="utf-8") as f:
            self._config.write(f)

    def delete(self) -> None:
        """Удаляет настройки, чтобы следующий запуск снова открыл мастер."""
        self.config_path.unlink(missing_ok=True)
        self._config.clear()

