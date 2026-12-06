"""Константы и перечисления приложения."""

from enum import Enum, IntEnum


class Role(str, Enum):
    """Роль приложения в сети организаций."""

    HEAD_OFFICE = "head_office"
    BRANCH = "branch"


class ChangeOperation(IntEnum):
    """Тип операции над сущностью, фиксируемый в записи Change.

    Внутреннее техническое перечисление: хранится в БД и экспортных
    файлах как целое число (0 — создание, 1 — изменение, 2 — удаление).
    """

    CREATE = 0
    UPDATE = 1
    DELETE = 2


class MaterialType(IntEnum):
    """Тип научного материала.

    Значения хранятся в БД как целые числа; краткий текст («С», «ДОК»…)
    и метки определяются таблицей ``ENUM_STRINGS`` в
    ``utils/string_resources.py`` (ключи — имена членов в нижнем регистре).
    """

    MESSAGE = 0
    DOCUMENT = 1
    REFERENCE = 2
    PRODUCT_SAMPLE = 3
    TECHNICAL_DOCUMENT = 4
    REPORT = 5


class EvaluationValue(IntEnum):
    """Значение оценки научного материала (веса — в EVALUATION_WEIGHTS)."""

    USELESS = 0
    INTERESTING = 1
    USEFUL = 2
    IMPORTANT = 3


class ScientificTaskType(IntEnum):
    """Тип научной задачи."""

    MAIN = 0
    ADDITIONAL = 1


class TelegramType(IntEnum):
    """Тип телеграммы."""

    THEMATIC = 0
    PROGRESS_REPORT = 1
    RESULTS_REPORT = 2


class TelegramReportType(IntEnum):
    """Тип доклада телеграммы."""

    REPORTED = 0
    URGENTLY_REPORTED = 1


class ReportType(IntEnum):
    """Тип формируемого аналитического отчёта."""

    MONTH = 0
    HALF_YEAR = 1


class SourceType(IntEnum):
    """Тип источника научного материала."""

    ANALYTICAL = 0
    INSTRUMENTAL = 1
    DIFFERENTIATED = 2
    VERIFICATION = 3
    MASS_MEDIA = 4


# Веса значений оценок (средний балл в статистике и дашборде)
EVALUATION_WEIGHTS = {
    EvaluationValue.USELESS: 0,
    EvaluationValue.INTERESTING: 1,
    EvaluationValue.USEFUL: 2,
    EvaluationValue.IMPORTANT: 3,
}

# Имя INI-файла настроек
CONFIG_FILE_NAME = "settings.ini"

# Срок хранения записей Change (в днях) по умолчанию; <= 0 — бессрочно
DEFAULT_CHANGES_RETENTION_DAYS = 30

# Директории приложения
LOGS_DIR = "Logs"
BACKUPS_DIR = "Backups"

# Поддиректории файлового хранилища
FILES_DIR = "Файлы"
TEMPLATES_DIR = "Шаблоны"
EXPORT_DIR = "Экспорт"
IMPORT_DIR = "Импорт"

# Поддиректория обращений в службу поддержки (внутри экспортной)
SUPPORT_DIR = "Поддержка"

# Подкаталоги внутри архива обращения в службу поддержки
SCREENSHOTS_DIR = "Скриншоты"
ARCHIVE_LOGS_DIR = "Логи"

# Поддиректории прикреплённых файлов
MATERIAL_FILES_DIR = "Научные материалы"
TELEGRAM_FILES_DIR = "Телеграммы"

# Поддиректория аватарок элементов ОШС
AVATARS_DIR = "Аватарки"

# Имена служебных директорий по ключам
DIRECTORY_NAMES = {
    "files": FILES_DIR,
    "templates": TEMPLATES_DIR,
    "export": EXPORT_DIR,
    "import": IMPORT_DIR,
    "support": SUPPORT_DIR,
    "screenshots": SCREENSHOTS_DIR,
    "archive_logs": ARCHIVE_LOGS_DIR,
    "material_files": MATERIAL_FILES_DIR,
    "telegram_files": TELEGRAM_FILES_DIR,
    "avatars": AVATARS_DIR,
}


def dir_name(key: str) -> str:
    """Возвращает имя служебной директории по ключу (неизвестный — как есть)."""
    return DIRECTORY_NAMES.get(key, key)

# Локализация
DEFAULT_LANGUAGE = "ru"

# Пагинация
DEFAULT_PAGE_SIZE = 50
