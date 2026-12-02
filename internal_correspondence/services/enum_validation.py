"""Проверка значений перечислений в БД на допустимость.

В БД хранятся целочисленные значения перечислений (IntEnum из
``core/constants.py``). Значение вне диапазона перечисления (например,
записанное более новой версией приложения) не сломает работу —
отобразится как есть, — но о нём стоит предупредить оператора.
"""

from typing import List, Tuple, Type

from sqlalchemy.orm import Session

from internal_correspondence.core.enums import ENUM_CLASSES, enum_value_key
from internal_correspondence.core.logging_config import get_logger
from internal_correspondence.orm.base import Base
from internal_correspondence.orm.models import (
    Evaluation,
    ReportDraft,
    ScientificMaterial,
    ScientificTask,
    Source,
    Telegram,
)

logger = get_logger("enum_validation")

# Колонки со значениями перечислений: (модель, имя колонки, имя перечисления)
ENUM_COLUMNS: List[Tuple[Type[Base], str, str]] = [
    (ScientificMaterial, "type", "material_type"),
    (Telegram, "type", "telegram_type"),
    (Telegram, "report_type", "telegram_report_type"),
    (ScientificTask, "type", "scientific_task_type"),
    (Source, "type", "source_type"),
    (Evaluation, "value", "evaluation_value"),
    (ReportDraft, "report_type", "report_type"),
]


def validate_enum_codes(session: Session) -> List[str]:
    """Возвращает предупреждения о значениях БД вне диапазона перечислений.

    В БД хранятся целые числа; известными считаются значения, для которых
    есть член соответствующего IntEnum (семантический ключ).
    """
    warnings: List[str] = []
    for model, column_name, enum_name in ENUM_COLUMNS:
        if enum_name not in ENUM_CLASSES:
            continue
        stored_values = {
            row[0]
            for row in session.query(getattr(model, column_name)).distinct()
            if row[0] is not None
        }
        unknown = sorted(
            int(value)
            for value in stored_values
            if enum_value_key(enum_name, int(value)) == str(int(value))
        )
        if unknown:
            warning = (
                f"{model.__name__}.{column_name}: неизвестные значения {unknown}"
            )
            logger.warning(warning)
            warnings.append(warning)
    return warnings
