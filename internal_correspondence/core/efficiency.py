"""Формула среднего балла оценок (коэффициент эффективности).

Средний балл по умолчанию — среднее арифметическое весов оценок документов
за период. По этой формуле считаются коэффициент эффективности элемента ОШС,
средний балл в статистике (критерий «Полученные оценки») и средняя оценка
на дашборде. Веса оценок, учёт неоценённых документов и пороги цветовой
подсветки настраиваются пользователем (кнопка-шестерёнка в карточке элемента
ОШС) и хранятся в полях ``efficiency_*`` настроек приложения (settings.ini).
Без настроек действуют веса ``EVALUATION_WEIGHTS`` из ``core/constants.py``.

Вместо стандартного среднего пользователь может задать собственную формулу —
арифметическое выражение над переменными ``n_<оценка>`` (количество оценок
значения), ``w_<оценка>`` (вес значения), ``n_eval`` (всего оценённых),
``n_none`` (без оценки), ``n_all`` (всего документов). Выражение разбирается
через ``ast`` с белым списком конструкций (``validate_formula`` /
``evaluate_formula``); ``eval`` вызывается без встроенных имён.
"""

import ast
import json
import math
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Dict, List, Optional, Tuple

from internal_correspondence.core.constants import (
    EVALUATION_WEIGHTS,
    EvaluationValue,
)

if TYPE_CHECKING:
    from internal_correspondence.core.settings import AppSettings

# Пороги подсветки по умолчанию: ниже 1 — красный, от 2 — зелёный
DEFAULT_THRESHOLD_LOW = 1.0
DEFAULT_THRESHOLD_HIGH = 2.0

# Ограничение длины пользовательской формулы
MAX_FORMULA_LENGTH = 500

# Итоговые переменные формулы: всего оценённых, без оценки, всего документов
TOTAL_VARIABLES = ("n_eval", "n_none", "n_all")


class FormulaError(ValueError):
    """Ошибка разбора или вычисления пользовательской формулы."""


# Разрешённые функции формулы
_FORMULA_FUNCTIONS = {
    "min": min,
    "max": max,
    "abs": abs,
    "round": round,
    "sqrt": math.sqrt,
}

# Белый список узлов синтаксического дерева формулы
_ALLOWED_NODES = (
    ast.Expression,
    ast.BinOp,
    ast.UnaryOp,
    ast.Call,
    ast.Name,
    ast.Load,
    ast.Constant,
)
_ALLOWED_BINOPS = (ast.Add, ast.Sub, ast.Mult, ast.Div, ast.FloorDiv, ast.Mod)
_ALLOWED_UNARYOPS = (ast.UAdd, ast.USub)


def _default_weights() -> Dict[EvaluationValue, float]:
    """Веса оценок по умолчанию (копия EVALUATION_WEIGHTS)."""
    return {member: float(weight) for member, weight in EVALUATION_WEIGHTS.items()}


def formula_variable_names() -> List[Tuple[str, str]]:
    """Имена переменных формулы: пары (имя, ключ значения перечисления).

    Для каждого значения оценки доступны ``n_<ключ>`` (количество) и
    ``w_<ключ>`` (вес); ключ — имя члена EvaluationValue в нижнем регистре.
    Итоговые переменные (``n_eval``, ``n_none``, ``n_all``) сюда не входят.
    """
    names: List[Tuple[str, str]] = []
    for member in EvaluationValue:
        key = member.name.lower()
        names.append((f"n_{key}", key))
        names.append((f"w_{key}", key))
    return names


def default_formula_text() -> str:
    """Текст формулы, эквивалентной стандартному среднему взвешенному."""
    terms = " + ".join(
        f"w_{member.name.lower()} * n_{member.name.lower()}"
        for member in EvaluationValue
    )
    return f"({terms}) / n_eval"


def _formula_variables(
    weights: Dict[EvaluationValue, float],
    counts: Dict[EvaluationValue, int],
    n_eval: int,
    n_none: int,
    n_all: int,
) -> Dict[str, float]:
    """Набор переменных формулы для конкретных данных периода."""
    variables: Dict[str, float] = {}
    for member in EvaluationValue:
        key = member.name.lower()
        variables[f"n_{key}"] = float(counts.get(member, 0))
        variables[f"w_{key}"] = float(weights.get(member, 0.0))
    variables["n_eval"] = float(n_eval)
    variables["n_none"] = float(n_none)
    variables["n_all"] = float(n_all)
    return variables


def validate_formula(text: str, variable_names: Optional[List[str]] = None) -> None:
    """Проверяет формулу; при недопустимой конструкции бросает FormulaError.

    Разрешены числа, переменные, арифметика (+ - * / // %), унарные +/-,
    скобки и вызовы функций min/max/abs/round/sqrt. Степень ``**`` не
    разрешена (защита от выражений вида 9**9**9) — квадраты записываются
    умножением, корни — через sqrt().
    """
    text = text.strip()
    if not text:
        raise FormulaError("пустое выражение")
    if len(text) > MAX_FORMULA_LENGTH:
        raise FormulaError(f"длина формулы больше {MAX_FORMULA_LENGTH} символов")
    try:
        tree = ast.parse(text, mode="eval")
    except SyntaxError as exc:
        raise FormulaError(f"синтаксическая ошибка: {exc.msg}") from exc
    allowed_names = set(_FORMULA_FUNCTIONS)
    if variable_names is not None:
        allowed_names.update(variable_names)
    for node in ast.walk(tree):
        if isinstance(node, (ast.operator, ast.unaryop)):
            # Конкретная операция проверяется на уровне BinOp/UnaryOp
            continue
        if not isinstance(node, _ALLOWED_NODES):
            raise FormulaError(
                f"недопустимая конструкция: {type(node).__name__}"
            )
        if isinstance(node, ast.BinOp) and not isinstance(node.op, _ALLOWED_BINOPS):
            raise FormulaError(
                f"недопустимая операция: {type(node.op).__name__}"
            )
        if isinstance(node, ast.UnaryOp) and not isinstance(
            node.op, _ALLOWED_UNARYOPS
        ):
            raise FormulaError(
                f"недопустимая операция: {type(node.op).__name__}"
            )
        if isinstance(node, ast.Constant):
            if isinstance(node.value, bool) or not isinstance(
                node.value, (int, float)
            ):
                raise FormulaError("разрешены только числовые константы")
        if isinstance(node, ast.Name):
            if node.id not in allowed_names:
                raise FormulaError(f"неизвестное имя: {node.id}")
        if isinstance(node, ast.Call):
            if (
                not isinstance(node.func, ast.Name)
                or node.func.id not in _FORMULA_FUNCTIONS
            ):
                raise FormulaError("разрешены только функции min/max/abs/round/sqrt")
            if node.keywords:
                raise FormulaError("именованные аргументы не разрешены")


def evaluate_formula(text: str, variables: Dict[str, float]) -> float:
    """Вычисляет формулу над переменными; ошибки — FormulaError."""
    validate_formula(text, list(variables))
    names = dict(variables)
    names.update(_FORMULA_FUNCTIONS)
    try:
        result = eval(  # pylint: disable=eval-used
            compile(ast.parse(text.strip(), mode="eval"), "<formula>", "eval"),
            {"__builtins__": {}},
            names,
        )
    except FormulaError:
        raise
    except Exception as exc:  # ZeroDivisionError, TypeError и т.п.
        raise FormulaError(f"ошибка вычисления: {exc}") from exc
    if isinstance(result, bool) or not isinstance(result, (int, float)):
        raise FormulaError("результат формулы — не число")
    result = float(result)
    if not math.isfinite(result):
        raise FormulaError("результат формулы не конечен")
    return result


@dataclass(frozen=True)
class EfficiencyConfig:
    """Параметры расчёта и подсветки коэффициента эффективности."""

    # Вес каждого значения оценки
    weights: Dict[EvaluationValue, float] = field(default_factory=_default_weights)
    # Учитывать неоценённые документы периода как оценённые нулевым весом
    # (только для стандартной формулы; своя формула использует n_none/n_all)
    count_unevaluated: bool = False
    # Собственная формула среднего балла; пустая строка — стандартная
    # формула (среднее взвешенное оценок)
    formula: str = ""
    # Пороги подсветки: ниже threshold_low — красный,
    # от threshold_low до threshold_high — оранжевый, от threshold_high — зелёный
    threshold_low: float = DEFAULT_THRESHOLD_LOW
    threshold_high: float = DEFAULT_THRESHOLD_HIGH

    def weight_of(self, value: int) -> Optional[float]:
        """Вес значения оценки (код IntEnum); None — значение без веса."""
        try:
            member = EvaluationValue(int(value))
        except ValueError:
            return None
        weight = self.weights.get(member)
        return None if weight is None else float(weight)

    def average(
        self, evaluation_counts: Dict[int, int], total_documents: int
    ) -> Optional[float]:
        """Средний балл по распределению оценок периода.

        ``evaluation_counts`` — количество документов по кодам значений
        оценок (могут встречаться коды вне перечисления — они не входят
        ни в числитель, ни в знаменатель, но вычитаются из числа
        неоценённых); ``total_documents`` — всего документов периода.
        None — среднее не определено (нет оценок или ошибка формулы).
        """
        counts: Dict[EvaluationValue, int] = {}
        for value, count in evaluation_counts.items():
            try:
                member = EvaluationValue(int(value))
            except ValueError:
                continue
            counts[member] = counts.get(member, 0) + count
        n_eval = sum(counts.values())
        n_none = max(total_documents - sum(evaluation_counts.values()), 0)
        if self.formula.strip():
            variables = _formula_variables(
                self.weights, counts, n_eval, n_none, total_documents
            )
            try:
                return evaluate_formula(self.formula, variables)
            except FormulaError:
                return None
        numerator = sum(
            float(self.weights.get(member, 0.0)) * count
            for member, count in counts.items()
        )
        denominator = n_eval + (n_none if self.count_unevaluated else 0)
        if not denominator:
            return None
        return numerator / denominator


def efficiency_config_from_settings(settings: "AppSettings") -> EfficiencyConfig:
    """Собирает конфигурацию из настроек; повреждённые значения игнорируются."""
    config = EfficiencyConfig()
    weights = dict(config.weights)
    raw_weights = (settings.efficiency_weights or "").strip()
    if raw_weights:
        try:
            data = json.loads(raw_weights)
        except (TypeError, ValueError):
            data = None
        if isinstance(data, dict):
            for key, value in data.items():
                try:
                    member = EvaluationValue(int(key))
                    weight = float(value)
                except (TypeError, ValueError):
                    continue
                if weight >= 0:
                    weights[member] = weight
    count_unevaluated = (settings.efficiency_count_unevaluated or "").strip().lower()
    # Сохранённая формула могла быть испорчена ручной правкой INI —
    # недопустимая формула заменяется стандартной
    formula = (settings.efficiency_formula or "").strip()
    if formula:
        try:
            validate_formula(formula, _all_variable_names())
        except FormulaError:
            formula = ""
    threshold_low = _parse_threshold(
        settings.efficiency_threshold_low, DEFAULT_THRESHOLD_LOW
    )
    threshold_high = _parse_threshold(
        settings.efficiency_threshold_high, DEFAULT_THRESHOLD_HIGH
    )
    if threshold_low >= threshold_high:
        threshold_low, threshold_high = DEFAULT_THRESHOLD_LOW, DEFAULT_THRESHOLD_HIGH
    return EfficiencyConfig(
        weights=weights,
        count_unevaluated=count_unevaluated == "true",
        formula=formula,
        threshold_low=threshold_low,
        threshold_high=threshold_high,
    )


def store_efficiency_config(settings: "AppSettings", config: EfficiencyConfig) -> None:
    """Записывает конфигурацию в поля настроек (сохраняет SettingsManager)."""
    settings.efficiency_weights = json.dumps(
        {str(int(member)): weight for member, weight in config.weights.items()},
        ensure_ascii=False,
    )
    settings.efficiency_count_unevaluated = "true" if config.count_unevaluated else "false"
    settings.efficiency_formula = config.formula.strip()
    settings.efficiency_threshold_low = str(config.threshold_low)
    settings.efficiency_threshold_high = str(config.threshold_high)


def _all_variable_names() -> List[str]:
    """Все допустимые имена переменных формулы (для валидации)."""
    names = [name for name, _key in formula_variable_names()]
    names.extend(TOTAL_VARIABLES)
    return names


def _parse_threshold(raw: str, default: float) -> float:
    """Разбирает порог подсветки; нечисловое или отрицательное — умолчание."""
    try:
        value = float((raw or "").strip())
    except (TypeError, ValueError):
        return default
    return value if value >= 0 else default
