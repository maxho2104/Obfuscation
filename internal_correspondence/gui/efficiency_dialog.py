"""Диалог редактирования формулы коэффициента эффективности.

Открывается кнопкой-шестерёнкой в заголовке таблицы оценок карточки
элемента ОШС. Позволяет изменить веса оценок, учёт неоценённых
документов и пороги цветовой подсветки коэффициента, а также задать
собственную формулу среднего балла (арифметическое выражение над
переменными n_*/w_*/n_eval/n_none/n_all, см. core/efficiency.py);
результат сохраняется в настройках приложения.
"""

from typing import Dict, Optional

from PyQt5.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QGroupBox,
    QLabel,
    QLineEdit,
    QMessageBox,
    QVBoxLayout,
)

from internal_correspondence.core.constants import EvaluationValue
from internal_correspondence.core.efficiency import (
    TOTAL_VARIABLES,
    EfficiencyConfig,
    FormulaError,
    default_formula_text,
    formula_variable_names,
    validate_formula,
)
from internal_correspondence.core.enums import enum_label, enum_value_display
from internal_correspondence.utils.string_resources import STRINGS


class EfficiencyFormulaDialog(QDialog):
    """Редактор весов оценок, своей формулы и порогов подсветки."""

    def __init__(
        self, config: Optional[EfficiencyConfig] = None, parent=None
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(STRINGS.dialog_efficiency_title)
        self.setMinimumWidth(460)
        self._setup_ui()
        self._load_config(config or EfficiencyConfig())

    def _setup_ui(self) -> None:
        layout = QVBoxLayout(self)
        hint = QLabel(STRINGS.efficiency_formula_hint)
        hint.setWordWrap(True)
        layout.addWidget(hint)

        # Веса оценок: строка на каждое значение перечисления
        weights_group = QGroupBox(STRINGS.efficiency_weights_group)
        weights_form = QFormLayout(weights_group)
        self._weight_spins: Dict[EvaluationValue, QDoubleSpinBox] = {}
        for member in EvaluationValue:
            code = enum_value_display("evaluation_value", int(member))
            spin = QDoubleSpinBox()
            spin.setRange(0.0, 100.0)
            spin.setDecimals(2)
            spin.setSingleStep(0.5)
            self._weight_spins[member] = spin
            weights_form.addRow(f"{enum_label('evaluation_value', code)}:", spin)
        self.count_unevaluated_check = QCheckBox(STRINGS.efficiency_count_unevaluated)
        weights_form.addRow(self.count_unevaluated_check)
        layout.addWidget(weights_group)

        # Своя формула среднего балла вместо стандартного среднего
        formula_group = QGroupBox(STRINGS.efficiency_custom_group)
        formula_layout = QVBoxLayout(formula_group)
        self.custom_formula_check = QCheckBox(STRINGS.efficiency_custom_enable)
        self.custom_formula_check.toggled.connect(self._on_custom_toggled)
        formula_layout.addWidget(self.custom_formula_check)
        self.formula_edit = QLineEdit()
        formula_layout.addWidget(self.formula_edit)
        legend = QLabel(self._variables_legend())
        legend.setWordWrap(True)
        legend_font = legend.font()
        legend_font.setPointSize(max(legend_font.pointSize() - 1, 7))
        legend.setFont(legend_font)
        formula_layout.addWidget(legend)
        layout.addWidget(formula_group)

        # Пороги цветовой подсветки коэффициента
        thresholds_group = QGroupBox(STRINGS.efficiency_thresholds_group)
        thresholds_form = QFormLayout(thresholds_group)
        self.threshold_low_spin = self._threshold_spin()
        self.threshold_high_spin = self._threshold_spin()
        thresholds_form.addRow(
            STRINGS.efficiency_threshold_low, self.threshold_low_spin
        )
        thresholds_form.addRow(
            STRINGS.efficiency_threshold_high, self.threshold_high_spin
        )
        layout.addWidget(thresholds_group)

        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        reset_btn = buttons.addButton(
            STRINGS.button_reset_defaults, QDialogButtonBox.ResetRole
        )
        reset_btn.clicked.connect(self._reset_defaults)
        buttons.accepted.connect(self._on_save)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    @staticmethod
    def _threshold_spin() -> QDoubleSpinBox:
        spin = QDoubleSpinBox()
        spin.setRange(0.0, 100.0)
        spin.setDecimals(2)
        spin.setSingleStep(0.25)
        return spin

    @staticmethod
    def _variables_legend() -> str:
        """Легенда переменных формулы: имя — расшифровка (по строке на пару)."""
        labels = {
            member.name.lower(): enum_label(
                "evaluation_value",
                enum_value_display("evaluation_value", int(member)),
            )
            for member in EvaluationValue
        }
        lines = []
        for name, key in formula_variable_names():
            template = (
                STRINGS.efficiency_var_count
                if name.startswith("n_")
                else STRINGS.efficiency_var_weight
            )
            lines.append(template.format(name=name, label=labels.get(key, key)))
        lines.append(STRINGS.efficiency_var_totals)
        lines.append(STRINGS.efficiency_formula_functions_hint)
        return "\n".join(lines)

    def _on_custom_toggled(self, checked: bool) -> None:
        """Включает поле формулы; пустое поле заполняется стандартной формулой."""
        self.formula_edit.setEnabled(checked)
        if checked and not self.formula_edit.text().strip():
            self.formula_edit.setText(default_formula_text())

    def _load_config(self, config: EfficiencyConfig) -> None:
        """Заполняет поля диалога из конфигурации."""
        for member, spin in self._weight_spins.items():
            spin.setValue(float(config.weights.get(member, 0.0)))
        self.count_unevaluated_check.setChecked(config.count_unevaluated)
        self.formula_edit.setText(config.formula or default_formula_text())
        self.custom_formula_check.setChecked(bool(config.formula.strip()))
        self.formula_edit.setEnabled(bool(config.formula.strip()))
        self.threshold_low_spin.setValue(config.threshold_low)
        self.threshold_high_spin.setValue(config.threshold_high)

    def _reset_defaults(self) -> None:
        """Возвращает значения по умолчанию (веса EVALUATION_WEIGHTS)."""
        self._load_config(EfficiencyConfig())

    def config(self) -> EfficiencyConfig:
        """Собирает конфигурацию из полей диалога."""
        formula = (
            self.formula_edit.text().strip()
            if self.custom_formula_check.isChecked()
            else ""
        )
        return EfficiencyConfig(
            weights={
                member: spin.value() for member, spin in self._weight_spins.items()
            },
            count_unevaluated=self.count_unevaluated_check.isChecked(),
            formula=formula,
            threshold_low=self.threshold_low_spin.value(),
            threshold_high=self.threshold_high_spin.value(),
        )

    def _thresholds_valid(self) -> bool:
        """Нижний порог подсветки должен быть меньше верхнего."""
        return self.threshold_low_spin.value() < self.threshold_high_spin.value()

    def _formula_error(self) -> Optional[str]:
        """Текст ошибки формулы или None, если формула допустима."""
        if not self.custom_formula_check.isChecked():
            return None
        names = [name for name, _key in formula_variable_names()]
        names.extend(TOTAL_VARIABLES)
        try:
            validate_formula(self.formula_edit.text(), names)
        except FormulaError as exc:
            return str(exc)
        return None

    def _on_save(self) -> None:
        error = self._formula_error()
        if error is not None:
            QMessageBox.warning(
                self,
                STRINGS.dialog_efficiency_title,
                STRINGS.msg_efficiency_formula_invalid.format(error=error),
            )
            return
        if not self._thresholds_valid():
            QMessageBox.warning(
                self,
                STRINGS.dialog_efficiency_title,
                STRINGS.msg_efficiency_thresholds_invalid,
            )
            return
        self.accept()
