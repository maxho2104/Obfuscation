"""Тесты кодов и меток перечислений, директорий, meta.json и валидации значений."""

import json
import os
import zipfile
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from internal_correspondence.core.constants import (
    MaterialType,
    ReportType,
    dir_name,
)
from internal_correspondence.core.database import DatabaseManager
from internal_correspondence.core.enums import (
    ENUM_CLASSES,
    enum_code_of,
    enum_codes,
    enum_label,
    enum_labels,
    enum_name_for_class,
    enum_weight,
)
from internal_correspondence.importexport.export_service import ExportService
from internal_correspondence.importexport.import_service import ImportService
from internal_correspondence.orm.models import (
    Branch,
    Country,
    ReportDraft,
    TerritorialUnit,
)
from internal_correspondence.services.change_tracking import register_change_tracking
from internal_correspondence.services.enum_validation import validate_enum_codes


@pytest.fixture
def db_manager(tmp_path: Path):
    register_change_tracking()
    db = DatabaseManager(f"sqlite:///{tmp_path / 'test.db'}")
    db.create_tables()
    yield db
    db.close()


class TestDirectories:
    """Имена служебных директорий из констант."""

    def test_known_and_unknown_keys(self):
        assert dir_name("export") == "Экспорт"
        assert dir_name("files") == "Файлы"
        assert dir_name("material_files") == "Научные материалы"
        assert dir_name("avatars") == "Аватарки"
        assert dir_name("неизвестный") == "неизвестный"


class TestEnumAccessors:
    """Доступ к кодам, меткам и весам перечислений."""

    def test_labels_and_codes(self):
        assert enum_labels("source_type")["СМИ"] == "Средства массовой информации"
        assert enum_label("evaluation_value", "П") == "Полезно"
        assert enum_label("evaluation_value", "НЕТ") == "НЕТ"  # фолбэк на код
        assert enum_codes("source_type") == ["А", "И", "Д", "П", "СМИ"]

    def test_weight_and_code_of(self):
        assert enum_weight("evaluation_value", "П") == 2
        assert enum_weight("material_type", "С") is None  # веса не заданы
        assert enum_code_of("telegram_type", "thematic") == "Т"
        with pytest.raises(ValueError):
            enum_code_of("telegram_type", "нет_такого")

    def test_enum_classes_cover_strings(self):
        """Каждое перечисление ENUM_STRINGS имеет IntEnum-класс и наоборот."""
        from internal_correspondence.utils.string_resources import ENUM_STRINGS

        assert set(ENUM_CLASSES) == set(ENUM_STRINGS)
        for enum_name, enum_class in ENUM_CLASSES.items():
            keys = {member.name.lower() for member in enum_class}
            assert keys == set(ENUM_STRINGS[enum_name]), enum_name

    def test_enum_name_for_class(self):
        assert enum_name_for_class("MaterialType") == "material_type"
        assert enum_name_for_class("НетТакого") is None


class TestExportMeta:
    """Метаданные экспортного архива."""

    def test_export_writes_meta_json(self, db_manager, tmp_path):
        storage = tmp_path / "storage"
        storage.mkdir()
        with db_manager.get_session() as session:
            session.add(Country(id="RUS", name="Россия"))
            session.commit()
            output = ExportService(session, storage).export()
            session.commit()

        with zipfile.ZipFile(output) as zf:
            meta = json.loads(zf.read("meta.json").decode("utf-8"))
        assert meta["app"] == "internal-correspondence"
        assert meta["exported_at"]
        assert "pack_id" not in meta
        assert "pack_version" not in meta

    def test_import_archive_with_legacy_pack_meta(self, db_manager, tmp_path):
        """Архивы старого формата с pack_id/pack_version в meta.json импортируются."""
        storage = tmp_path / "storage"
        storage.mkdir()
        archive = tmp_path / "legacy_pack.zip"
        with zipfile.ZipFile(archive, "w") as zf:
            zf.writestr("meta.json", json.dumps({
                "app": "internal-correspondence",
                "pack_id": "hospital-pack",
                "pack_version": "2.0",
            }))
            zf.writestr("export.json", json.dumps(
                {"Country": {"RUS": {"id": "RUS", "name": "Россия"}}},
                ensure_ascii=False,
            ))
        with db_manager.get_session() as session:
            result = ImportService(session, storage, "head_office").import_archive(archive)
        assert result["warnings"] == []
        assert result["imported"] == 1

    def test_import_legacy_archive_without_meta(self, db_manager, tmp_path):
        storage = tmp_path / "storage"
        storage.mkdir()
        archive = tmp_path / "legacy.zip"
        with zipfile.ZipFile(archive, "w") as zf:
            zf.writestr("export.json", json.dumps(
                {"Country": {"RUS": {"id": "RUS", "name": "Россия"}}},
                ensure_ascii=False,
            ))
        with db_manager.get_session() as session:
            result = ImportService(session, storage, "head_office").import_archive(archive)
        assert result["warnings"] == []


class TestEnumValidation:
    """Проверка значений перечислений в БД на допустимость."""

    def test_unknown_value_warns(self, db_manager):
        with db_manager.get_session() as session:
            session.add(TerritorialUnit(id="MSK", name="Москва"))
            session.add(Branch(id="F1", name="Ф", short_name="Ф", territorial_unit_id="MSK"))
            session.commit()
            from internal_correspondence.orm.models import ScientificMaterial

            # 99 вне диапазона MaterialType — например, данные новой версии
            session.add(ScientificMaterial(type=99, name="М", branch_id="F1"))
            session.commit()
            warnings = validate_enum_codes(session)
        assert any("99" in warning for warning in warnings)

    def test_known_values_no_warnings(self, db_manager):
        with db_manager.get_session() as session:
            session.add(TerritorialUnit(id="MSK", name="Москва"))
            session.add(Branch(id="F1", name="Ф", short_name="Ф", territorial_unit_id="MSK"))
            session.commit()
            from internal_correspondence.orm.models import ScientificMaterial

            session.add(ScientificMaterial(type=MaterialType.DOCUMENT, name="М", branch_id="F1"))
            session.add(
                ReportDraft(
                    report_type=ReportType.HALF_YEAR,
                    year=2026,
                    period_number=2,
                    branch_id="F1",
                )
            )
            session.commit()
            assert validate_enum_codes(session) == []
