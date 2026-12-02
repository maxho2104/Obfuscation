"""Коды, метки и веса значений перечислений.

БД и экспортные файлы хранят целочисленные значения перечислений
(IntEnum из ``core/constants.py``); краткие коды и метки определяются
таблицей ``ENUM_STRINGS`` в ``utils/string_resources.py``, веса оценок —
``EVALUATION_WEIGHTS`` в ``core/constants.py``. Имена членов IntEnum
совпадают с ключами таблицы (в нижнем регистре).
"""

from enum import IntEnum
from typing import Dict, List, Optional, Tuple, Type

from internal_correspondence.core.constants import (
    EVALUATION_WEIGHTS,
    EvaluationValue,
    MaterialType,
    ReportType,
    ScientificTaskType,
    SourceType,
    TelegramReportType,
    TelegramType,
)
from internal_correspondence.utils.string_resources import ENUM_STRINGS

# Имя перечисления -> класс IntEnum
ENUM_CLASSES: Dict[str, Type[IntEnum]] = {
    "material_type": MaterialType,
    "evaluation_value": EvaluationValue,
    "scientific_task_type": ScientificTaskType,
    "telegram_type": TelegramType,
    "telegram_report_type": TelegramReportType,
    "source_type": SourceType,
    "report_type": ReportType,
}


def enum_value_key(enum_name: str, value: int) -> str:
    """Возвращает семантический ключ для целочисленного значения.

    Неизвестное число возвращается как строковое представление.
    """
    enum_class = ENUM_CLASSES.get(enum_name)
    if enum_class is None:
        return str(value)
    try:
        return enum_class(int(value)).name.lower()
    except ValueError:
        return str(value)


def enum_code_of(enum_name: str, key: str) -> str:
    """Возвращает код значения по семантическому ключу."""
    try:
        return ENUM_STRINGS[enum_name][key][0]
    except KeyError:
        raise ValueError(
            f"В перечислении '{enum_name}' нет значения с ключом '{key}'"
        ) from None


def enum_value_display(enum_name: str, value: Optional[int]) -> str:
    """Возвращает краткий код для целочисленного значения.

    Пустое значение -> пустая строка; неизвестное число -> его строковое
    представление; ключ без кода -> сам ключ.
    """
    if value is None:
        return ""
    key = enum_value_key(enum_name, value)
    if key == str(value):
        return key  # значение вне диапазона перечисления
    try:
        return enum_code_of(enum_name, key)
    except ValueError:
        return key


def enum_labels(enum_name: str) -> Dict[str, str]:
    """Возвращает отображение {код: метка} значений перечисления."""
    return {code: label for code, label in ENUM_STRINGS[enum_name].values()}


def enum_label(enum_name: str, code: str) -> str:
    """Возвращает метку кода перечисления с фолбэком на сам код."""
    return enum_labels(enum_name).get(code, code)


def enum_codes(enum_name: str) -> List[str]:
    """Возвращает коды значений перечисления в порядке объявления."""
    return [code for code, _label in ENUM_STRINGS[enum_name].values()]


def enum_weight(enum_name: str, code: str) -> Optional[int]:
    """Возвращает весовой коэффициент кода (None — веса не заданы)."""
    if ENUM_CLASSES.get(enum_name) is not EvaluationValue:
        return None
    entries = ENUM_STRINGS.get(enum_name, {})
    key = next((k for k, (c, _label) in entries.items() if c == code), None)
    if key is None:
        return None
    try:
        member = EvaluationValue[key.upper()]
    except KeyError:
        return None
    return EVALUATION_WEIGHTS.get(member)


def enum_choices(enum_name: str) -> List[Tuple[int, str]]:
    """Возвращает пары (значение, 'метка (код)') для наполнения комбобоксов."""
    choices: List[Tuple[int, str]] = []
    for member in ENUM_CLASSES[enum_name]:
        code = enum_value_display(enum_name, int(member))
        label = enum_label(enum_name, code)
        choices.append((int(member), f"{label} ({code})"))
    return choices


def enum_name_for_class(enum_class_name: str) -> Optional[str]:
    """Возвращает имя перечисления по имени IntEnum-класса.

    Неизвестному классу соответствует None.
    """
    for enum_name, enum_class in ENUM_CLASSES.items():
        if enum_class.__name__ == enum_class_name:
            return enum_name
    return None
