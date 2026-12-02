"""Тесты формулы коэффициента эффективности: конфигурация, расчёт, диалог."""

import os
from datetime import date

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt5.QtWidgets import QApplication

from internal_correspondence.core.constants import (
    EVALUATION_WEIGHTS,
    EvaluationValue,
    MaterialType,
)
from internal_correspondence.core.database import DatabaseManager
from internal_correspondence.core.efficiency import (
    TOTAL_VARIABLES,
    EfficiencyConfig,
    FormulaError,
    default_formula_text,
    efficiency_config_from_settings,
    evaluate_formula,
    formula_variable_names,
    store_efficiency_config,
    validate_formula,
)
from internal_correspondence.core.settings import AppSettings
from internal_correspondence.gui.efficiency_dialog import EfficiencyFormulaDialog
from internal_correspondence.orm.models import (
    Branch,
    Consumer,
    Department,
    Employee,
    Evaluation,
    ScientificMaterial,
    TerritorialUnit,
)
from internal_correspondence.reports.dashboard_service import (
    DashboardFilter,
    DashboardService,
)
from internal_correspondence.reports.statistics_service import (
    CRITERION_EVALUATION,
    PERIOD_YEAR,
    Period,
    StatisticsQuery,
    StatisticsService,
)
from internal_correspondence.services.change_tracking import register_change_tracking
from internal_correspondence.services.element_stats_service import ElementStatsService
from internal_correspondence.utils.string_resources import STRINGS


@pytest.fixture(scope="function")
def db_manager(tmp_path):
    register_change_tracking()
    db = DatabaseManager(f"sqlite:///{tmp_path / 'efficiency.db'}")
    db.create_tables()
    yield db
    db.close()


@pytest.fixture(scope="module")
def qt_app():
    app = QApplication.instance() or QApplication([])
    yield app


@pytest.fixture(scope="function")
def employee_with_documents(db_manager):
    """Сотрудник с оценёнными (П, В) и неоценённым материалами."""
    session = db_manager.get_session()
    session.add(TerritorialUnit(id="TU", name="Единица"))
    session.add(
        Branch(id="F1", name="Филиал 1", short_name="Ф1", territorial_unit_id="TU")
    )
    session.flush()
    department = Department(name="Отдел", branch_id="F1", active=True)
    session.add(department)
    session.flush()
    employee = Employee(
        last_name="Иванов", first_name="Иван",
        department_id=department.id, active=True,
    )
    session.add(employee)
    session.add(Consumer(id="C1", short_name="П1", name="Потребитель 1"))
    session.flush()

    def make_material(day, value=None):
        material = ScientificMaterial(
            type=MaterialType.MESSAGE,
            name=f"Материал {day}",
            branch_id="F1",
            outgoing_number=f"1-{day}",
            outgoing_date=date(2026, 6, day),
            consumer_id="C1",
        )
        material.employees.append(employee)
        session.add(material)
        session.flush()
        if value is not None:
            evaluation = Evaluation(value=value, date=date(2026, 6, day))
            evaluation.materials.append(material)
            session.add(evaluation)
        return material

    make_material(1, EvaluationValue.USEFUL)      # вес 2
    make_material(10, EvaluationValue.IMPORTANT)  # вес 3
    make_material(20)                             # без оценки
    session.commit()
    return session, employee


PERIOD = Period(label="Июнь 2026", start=date(2026, 6, 1), end=date(2026, 6, 30))


# ----------------------------------------------------------------------
# Конфигурация
# ----------------------------------------------------------------------


def test_config_defaults():
    """Умолчания совпадают с EVALUATION_WEIGHTS и порогами 1/2."""
    config = EfficiencyConfig()
    assert config.weight_of(int(EvaluationValue.USELESS)) == 0.0
    assert config.weight_of(int(EvaluationValue.IMPORTANT)) == 3.0
    assert config.count_unevaluated is False
    assert config.threshold_low == 1.0
    assert config.threshold_high == 2.0
    assert config.weight_of(999) is None  # значение вне перечисления


def test_config_roundtrip_settings():
    """Конфигурация сохраняется в настройки и читается обратно без потерь."""
    config = EfficiencyConfig(
        weights={
            EvaluationValue.USELESS: 0.0,
            EvaluationValue.INTERESTING: 1.5,
            EvaluationValue.USEFUL: 4.0,
            EvaluationValue.IMPORTANT: 10.0,
        },
        count_unevaluated=True,
        threshold_low=2.5,
        threshold_high=6.0,
    )
    settings = AppSettings()
    store_efficiency_config(settings, config)
    restored = efficiency_config_from_settings(settings)
    assert restored == config


def test_config_from_empty_settings():
    """Пустые поля настроек дают умолчания."""
    assert efficiency_config_from_settings(AppSettings()) == EfficiencyConfig()


def test_config_from_broken_settings():
    """Повреждённые значения настроек заменяются умолчаниями."""
    settings = AppSettings()
    settings.efficiency_weights = "{не json"
    settings.efficiency_count_unevaluated = "да"
    settings.efficiency_threshold_low = "abc"
    settings.efficiency_threshold_high = "-5"
    config = efficiency_config_from_settings(settings)
    assert config == EfficiencyConfig()


def test_config_partial_weights_and_inverted_thresholds():
    """Частичный JSON весов дополняется умолчаниями, инвертированные пороги — тоже."""
    settings = AppSettings()
    settings.efficiency_weights = '{"3": 7.5}'
    settings.efficiency_threshold_low = "3.0"
    settings.efficiency_threshold_high = "1.0"
    config = efficiency_config_from_settings(settings)
    assert config.weight_of(int(EvaluationValue.IMPORTANT)) == 7.5
    assert config.weight_of(int(EvaluationValue.USEFUL)) == 2.0
    assert (config.threshold_low, config.threshold_high) == (1.0, 2.0)


# ----------------------------------------------------------------------
# Расчёт коэффициента
# ----------------------------------------------------------------------


def _avg_weight(session, employee, config=None):
    service = ElementStatsService(session, efficiency=config)
    stats, _previous = service.period_stats_pair(
        "employee", str(employee.id), PERIOD
    )
    return stats.avg_weight


def test_avg_weight_default(employee_with_documents):
    """По умолчанию — среднее весов EVALUATION_WEIGHTS: (2 + 3) / 2."""
    session, employee = employee_with_documents
    assert _avg_weight(session, employee) == 2.5


def test_avg_weight_custom_weights(employee_with_documents):
    """Веса из конфигурации заменяют EVALUATION_WEIGHTS."""
    session, employee = employee_with_documents
    config = EfficiencyConfig(
        weights={member: 10.0 for member in EVALUATION_WEIGHTS}
    )
    assert _avg_weight(session, employee, config) == 10.0


def test_avg_weight_counts_unevaluated(employee_with_documents):
    """Неоценённые документы идут в среднее с нулевым весом."""
    session, employee = employee_with_documents
    config = EfficiencyConfig(count_unevaluated=True)
    assert _avg_weight(session, employee, config) == round((2 + 3 + 0) / 3, 2)


# ----------------------------------------------------------------------
# Средний балл в статистике и на дашборде — по той же формуле
# ----------------------------------------------------------------------


def _statistics_summary(session, config=None):
    service = StatisticsService(session, efficiency=config)
    result = service.calculate(
        StatisticsQuery(
            model_class=ScientificMaterial,
            criterion=CRITERION_EVALUATION,
            period_type=PERIOD_YEAR,
            year=2026,
        )
    )
    return result.summary


def _dashboard_average(session, config=None):
    service = DashboardService(session, "head_office", efficiency=config)
    return service.load(DashboardFilter(year=2026)).evaluation_average


def test_statistics_summary_default(employee_with_documents):
    """Статистика без конфигурации: средний балл по EVALUATION_WEIGHTS."""
    session, _employee = employee_with_documents
    # Полезно (вес 2) + Важно (вес 3) → 5/2 = 2.50
    assert _statistics_summary(session) == STRINGS.stats_avg_score.format(
        value="2.50"
    )


def test_statistics_summary_custom_config(employee_with_documents):
    """Статистика использует веса формулы и учёт неоценённых документов."""
    session, _employee = employee_with_documents
    config = EfficiencyConfig(
        weights={member: 10.0 for member in EVALUATION_WEIGHTS}
    )
    assert _statistics_summary(session, config) == STRINGS.stats_avg_score.format(
        value="10.00"
    )
    counted = EfficiencyConfig(count_unevaluated=True)
    assert _statistics_summary(session, counted) == STRINGS.stats_avg_score.format(
        value=f"{(2 + 3 + 0) / 3:.2f}"
    )


def test_dashboard_average_uses_formula(employee_with_documents):
    """Дашборд считает среднюю оценку по той же формуле."""
    session, _employee = employee_with_documents
    assert _dashboard_average(session) == 2.5
    config = EfficiencyConfig(
        weights={member: 10.0 for member in EVALUATION_WEIGHTS}
    )
    assert _dashboard_average(session, config) == 10.0
    counted = EfficiencyConfig(count_unevaluated=True)
    assert _dashboard_average(session, counted) == pytest.approx((2 + 3 + 0) / 3)


# ----------------------------------------------------------------------
# Собственная формула
# ----------------------------------------------------------------------


def _variable_names():
    names = [name for name, _key in formula_variable_names()]
    names.extend(TOTAL_VARIABLES)
    return names


def test_validate_formula_accepts_default_text():
    """Стандартная формула и типовые выражения проходят валидацию."""
    validate_formula(default_formula_text(), _variable_names())
    validate_formula("min(n_eval, 10) + abs(-2) * 1.5", _variable_names())
    validate_formula("sqrt(w_useful) // 2 % 3", _variable_names())


@pytest.mark.parametrize(
    "bad",
    [
        "",
        "x + 1",                       # неизвестное имя
        "__import__('os')",            # вызов недопустимой функции
        "open('f')",
        "n_eval.__class__",            # обращение к атрибуту
        "[1, 2][0]",                   # индексация
        "n_eval if n_eval else 0",     # условное выражение
        "2 ** 8",                      # степень
        "lambda: 1",
        "'строка'",                    # нечисловая константа
        "True",
        "min(n_eval, key=abs)",        # именованные аргументы
        "1 +",                         # синтаксическая ошибка
    ],
)
def test_validate_formula_rejects(bad):
    with pytest.raises(FormulaError):
        validate_formula(bad, _variable_names())


def test_evaluate_formula_computes():
    variables = {name: 2.0 for name in _variable_names()}
    assert evaluate_formula("n_eval * 2 + 1", variables) == 5.0
    assert evaluate_formula("min(n_eval, 1.5)", variables) == 1.5
    with pytest.raises(FormulaError):
        evaluate_formula("1 / (n_eval - 2)", variables)  # деление на ноль


def test_average_with_custom_formula():
    """Своя формула получает количества, веса и итоговые переменные."""
    config = EfficiencyConfig(formula="(w_important * n_important) / n_all")
    # Одна оценка «В» (вес 3) из четырёх документов
    assert config.average({3: 1, 2: 1}, 4) == 0.75
    # n_none — документы без оценки
    assert EfficiencyConfig(formula="n_none").average({3: 1}, 4) == 3.0


def test_average_custom_formula_error_returns_none():
    """Ошибка вычисления своей формулы даёт «нет значения», а не исключение."""
    config = EfficiencyConfig(formula="1 / n_eval")
    assert config.average({}, 5) is None


def test_default_formula_text_equivalent_to_standard():
    """Текст стандартной формулы даёт тот же результат, что и её отсутствие."""
    counts = {0: 1, 1: 2, 2: 3, 3: 4}
    standard = EfficiencyConfig().average(counts, 12)
    custom = EfficiencyConfig(formula=default_formula_text()).average(counts, 12)
    assert custom == standard


def test_avg_weight_custom_formula(employee_with_documents):
    """Коэффициент элемента ОШС считается по своей формуле."""
    session, employee = employee_with_documents
    # Сумма взвешенных оценок без деления: 3*1 + 2*1 = 5
    config = EfficiencyConfig(
        formula="w_important * n_important + w_useful * n_useful"
    )
    assert _avg_weight(session, employee, config) == 5.0


def test_config_roundtrip_with_formula():
    """Формула сохраняется в настройки и читается обратно."""
    config = EfficiencyConfig(formula="n_eval / n_all")
    settings = AppSettings()
    store_efficiency_config(settings, config)
    assert efficiency_config_from_settings(settings).formula == "n_eval / n_all"


def test_config_broken_formula_in_settings_dropped():
    """Испорченная ручной правкой формула заменяется стандартной."""
    settings = AppSettings()
    settings.efficiency_formula = "__import__('os')"
    assert efficiency_config_from_settings(settings).formula == ""


def test_dialog_custom_formula(qt_app):
    """Диалог: включение своей формулы, валидация, сбор конфигурации."""
    dialog = EfficiencyFormulaDialog()
    # По умолчанию своя формула выключена, поле заполнено стандартной
    assert not dialog.custom_formula_check.isChecked()
    assert not dialog.formula_edit.isEnabled()
    assert dialog.config().formula == ""
    dialog.custom_formula_check.setChecked(True)
    assert dialog.formula_edit.isEnabled()
    assert dialog.formula_edit.text() == default_formula_text()
    assert dialog.config().formula == default_formula_text()
    # Недопустимая формула отклоняется валидацией
    dialog.formula_edit.setText("__import__('os')")
    assert dialog._formula_error() is not None
    dialog.formula_edit.setText("n_eval / n_all")
    assert dialog._formula_error() is None
    dialog.close()


def test_dialog_loads_custom_formula(qt_app):
    """Диалог заполняется из конфигурации с собственной формулой."""
    source = EfficiencyConfig(formula="n_none + 1")
    dialog = EfficiencyFormulaDialog(source)
    assert dialog.custom_formula_check.isChecked()
    assert dialog.formula_edit.text() == "n_none + 1"
    assert dialog.config().formula == "n_none + 1"
    # «Сбросить» выключает свою формулу
    dialog._reset_defaults()
    assert dialog.config().formula == ""
    dialog.close()


# ----------------------------------------------------------------------
# Диалог
# ----------------------------------------------------------------------


def test_dialog_loads_and_returns_config(qt_app):
    """Диалог заполняется из конфигурации и собирает её обратно."""
    source = EfficiencyConfig(
        weights={member: 5.0 for member in EVALUATION_WEIGHTS},
        count_unevaluated=True,
        threshold_low=1.5,
        threshold_high=4.0,
    )
    dialog = EfficiencyFormulaDialog(source)
    assert dialog.config() == source
    dialog.close()


def test_dialog_defaults(qt_app):
    """Без конфигурации диалог показывает умолчания, «Сбросить» их возвращает."""
    dialog = EfficiencyFormulaDialog()
    assert dialog.config() == EfficiencyConfig()
    dialog.threshold_low_spin.setValue(2.0)
    dialog.threshold_high_spin.setValue(5.0)
    dialog.count_unevaluated_check.setChecked(True)
    dialog._reset_defaults()
    assert dialog.config() == EfficiencyConfig()
    dialog.close()


def test_dialog_thresholds_validation(qt_app):
    """Инвертированные пороги отклоняются валидацией."""
    dialog = EfficiencyFormulaDialog()
    assert dialog._thresholds_valid()
    dialog.threshold_low_spin.setValue(3.0)
    dialog.threshold_high_spin.setValue(3.0)
    assert not dialog._thresholds_valid()
    dialog.close()
