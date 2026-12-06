"""Формирование архива обращения в службу поддержки.

Архив ``bag_<индекс филиала>.zip`` складывается в поддиректорию
«Поддержка» экспортной директории файлового хранилища и содержит:

* текстовый файл ``учет-<индекс филиала>-ошибки.txt`` с описанием
  проблемы, сведениями о приложении и контактами поддержки;
* прикреплённые пользователем скриншоты (каталог «Скриншоты»);
* журналы приложения за текущий и пять предшествующих дней
  (каталог «Логи»).

Модуль не зависит от Qt: его можно использовать и в тестах, и в
консольных сценариях.
"""

import os
import re
import zipfile
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import List, Optional, Sequence

from internal_correspondence.core.constants import dir_name
from internal_correspondence.core.logging_config import get_logger
from internal_correspondence.utils.string_resources import STRINGS

logger = get_logger("support")

# Сколько предшествующих дней журналов прикладывать к обращению
LOG_DAYS_BACK = 5

# Имена журналов: app.log (текущий) и app.log.YYYY-MM-DD (архивные копии
# TimedRotatingFileHandler)
_LOG_NAME_RE = re.compile(r"^app\.log(?:\.(\d{4}-\d{2}-\d{2}))?$")

# Символы, недопустимые в имени файла (Windows и AstraLinux)
_UNSAFE_NAME_RE = re.compile(r"[^0-9A-Za-zА-Яа-яЁё._-]+")

# Ограничение длины индекса в имени файла
_MAX_INDEX_LENGTH = 64


@dataclass
class SupportRequest:
    """Данные обращения в службу поддержки."""

    index: str
    message: str
    screenshots: Sequence[Path] = ()
    app_version: str = ""
    role_label: str = ""
    sender: str = ""


def sanitize_name_part(value: str) -> str:
    """Приводит фрагмент имени файла к безопасному виду."""
    cleaned = _UNSAFE_NAME_RE.sub("_", str(value or "").strip())
    return cleaned.strip("._")[:_MAX_INDEX_LENGTH]


def support_index(branch_id: Optional[str], role: Optional[str] = None) -> str:
    """Возвращает индекс филиала для имён файлов обращения.

    Для филиала это его код из настроек; для головного офиса —
    значение роли (``head_office``), так как филиала нет.
    """
    branch = sanitize_name_part(branch_id or "")
    if branch:
        return branch
    return sanitize_name_part(role or "") or "unknown"


def support_directory(storage_root: Path) -> Path:
    """Возвращает каталог обращений в службу поддержки."""
    return Path(storage_root) / dir_name("export") / dir_name("support")


def current_user_name() -> str:
    """Возвращает имя пользователя операционной системы."""
    for variable in ("USERNAME", "USER", "LOGNAME"):
        value = os.environ.get(variable, "").strip()
        if value:
            return value
    return ""


def collect_log_files(
    logs_dir: Optional[Path],
    days: int = LOG_DAYS_BACK,
    today: Optional[date] = None,
) -> List[Path]:
    """Возвращает журналы за ``today`` и ``days`` предшествующих дней.

    Текущий ``app.log`` считается журналом за сегодня; архивные копии
    ``app.log.YYYY-MM-DD`` отбираются по дате в имени. Результат
    упорядочен от старых журналов к новым.
    """
    if logs_dir is None:
        return []
    directory = Path(logs_dir)
    if not directory.is_dir():
        return []

    current_day = today or date.today()
    oldest_day = current_day - timedelta(days=days)
    found: List[tuple] = []
    for path in directory.iterdir():
        if not path.is_file():
            continue
        match = _LOG_NAME_RE.match(path.name)
        if match is None:
            continue
        suffix = match.group(1)
        if suffix is None:
            found.append((current_day, path.name, path))
            continue
        try:
            log_day = date.fromisoformat(suffix)
        except ValueError:
            continue
        if oldest_day <= log_day <= current_day:
            found.append((log_day, path.name, path))
    found.sort(key=lambda item: (item[0], item[1]))
    return [item[2] for item in found]


def render_message_text(
    request: SupportRequest,
    created_at: datetime,
    log_names: Sequence[str] = (),
) -> str:
    """Формирует текст файла обращения."""
    version = f" (версия {request.app_version})" if request.app_version else ""
    lines = [
        STRINGS.support_report_title,
        "",
        STRINGS.support_report_app.format(app=STRINGS.app_title, version=version),
        STRINGS.support_report_role.format(role=request.role_label or "—"),
        STRINGS.support_report_created.format(
            date=created_at.strftime("%d.%m.%Y %H:%M")
        ),
        STRINGS.support_report_sender.format(sender=request.sender or "—"),
        STRINGS.support_report_contacts.format(
            phone=STRINGS.support_contact_phone_value,
            email=STRINGS.support_contact_email_value,
        ),
        "",
        STRINGS.support_report_message_header,
        request.message.strip(),
        "",
        STRINGS.support_report_attachments.format(
            count=len(request.screenshots)
        ),
        STRINGS.support_report_logs.format(names=", ".join(log_names) or "—"),
        "",
    ]
    return "\n".join(lines)


def _unique_archive_name(name: str, used: set) -> str:
    """Подбирает имя внутри архива, не совпадающее с уже добавленными."""
    candidate = name
    stem = Path(name).stem
    suffix = Path(name).suffix
    counter = 2
    while candidate.lower() in used:
        candidate = f"{stem}_{counter}{suffix}"
        counter += 1
    used.add(candidate.lower())
    return candidate


def build_support_archive(
    storage_root: Path,
    request: SupportRequest,
    logs_dir: Optional[Path] = None,
    days: int = LOG_DAYS_BACK,
    created_at: Optional[datetime] = None,
) -> Path:
    """Собирает архив обращения и возвращает путь к нему.

    Существующий архив с тем же именем перезаписывается: имя
    ``bag_<индекс филиала>.zip`` закреплено требованиями.
    """
    created_at = created_at or datetime.now()
    index = sanitize_name_part(request.index) or "unknown"

    target_dir = support_directory(storage_root)
    target_dir.mkdir(parents=True, exist_ok=True)
    archive_path = target_dir / f"bag_{index}.zip"

    log_files = collect_log_files(logs_dir, days=days, today=created_at.date())
    text_body = render_message_text(
        request, created_at, [path.name for path in log_files]
    )
    text_name = f"учет-{index}-ошибки.txt"

    used_shots: set = set()
    with zipfile.ZipFile(archive_path, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(text_name, text_body.encode("utf-8"))
        screenshots_dir = dir_name("screenshots")
        for screenshot in request.screenshots:
            path = Path(screenshot)
            if not path.is_file():
                logger.warning("Скриншот не найден и пропущен: %s", path)
                continue
            name = _unique_archive_name(path.name, used_shots)
            archive.write(path, f"{screenshots_dir}/{name}")
        logs_archive_dir = dir_name("archive_logs")
        for log_path in log_files:
            archive.write(log_path, f"{logs_archive_dir}/{log_path.name}")

    logger.info("Обращение в поддержку сформировано: %s", archive_path)
    return archive_path
