"""Тесты экспорта по филиалам, meta.json/missing.json и анализа импорта."""

import json
import os
import re
import uuid
import zipfile
from datetime import date, datetime
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from internal_correspondence.core.constants import (
    ChangeOperation,
    MaterialType,
    Role,
)
from internal_correspondence.core.database import DatabaseManager
from internal_correspondence.importexport.branch_scope import (
    branches_for_change,
    pending_branch_ids,
)
from internal_correspondence.importexport.export_service import (
    ExportError,
    ExportService,
    archive_filename,
)
from internal_correspondence.importexport.import_service import ImportService
from internal_correspondence.orm.models import (
    AddedTask,
    Branch,
    Change,
    Country,
    Department,
    Employee,
    Evaluation,
    EvaluationList,
    FileRecord,
    MissingRequest,
    ScientificMaterial,
    ScientificTask,
    Source,
    TerritorialUnit,
    WorkingGroup,
)
from internal_correspondence.services.change_tracking import register_change_tracking
from internal_correspondence.services.task_distribution_service import (
    NODE_BRANCH,
    NODE_DEPARTMENT,
    NODE_EMPLOYEE,
    NODE_REGION,
    NODE_WORKGROUP,
)


@pytest.fixture(scope="function")
def db_manager(tmp_path: Path):
    register_change_tracking()
    db = DatabaseManager(f"sqlite:///{tmp_path / 'test.db'}")
    db.create_tables()
    yield db
    db.close()


def _storage(tmp_path: Path) -> Path:
    storage = tmp_path / "storage"
    storage.mkdir(exist_ok=True)
    return storage


def _setup_two_branches(session) -> None:
    """Два филиала: документы, ОШС первого, справочники."""
    session.add(TerritorialUnit(id="MSK", name="Москва"))
    session.add(
        Branch(id="FIL001", name="Филиал 1", short_name="Ф-1", territorial_unit_id="MSK")
    )
    session.add(
        Branch(id="FIL002", name="Филиал 2", short_name="Ф-2", territorial_unit_id="MSK")
    )
    session.add(Country(id="RUS", name="Россия"))
    session.commit()
    for branch_id, count in (("FIL001", 2), ("FIL002", 1)):
        for index in range(count):
            session.add(
                ScientificMaterial(
                    type=MaterialType.MESSAGE,
                    outgoing_number=f"ИСХ-{branch_id}-{index + 1}",
                    outgoing_date=date(2026, 9, index + 1),
                    name=f"Материал {branch_id}-{index}",
                    branch_id=branch_id,
                )
            )
    department = Department(name="Отдел", branch_id="FIL001")
    department.employees.append(Employee(last_name="Иванов", first_name="Иван"))
    session.add(department)
    session.commit()


def _read_json(archive: Path, name: str) -> dict:
    with zipfile.ZipFile(archive) as zf:
        return json.loads(zf.read(name).decode("utf-8"))


def _changes_for(session, entity_name: str) -> list:
    return (
        session.query(Change).filter(Change.entity_name == entity_name).all()
    )


# --- резолвер «сущность → филиал» ---


def test_branch_scope_resolution(db_manager: DatabaseManager) -> None:
    with db_manager.get_session() as session:
        _setup_two_branches(session)
        material = (
            session.query(ScientificMaterial)
            .filter_by(branch_id="FIL001")
            .first()
        )
        evaluation = Evaluation(
            value=2, date=date(2026, 9, 10), materials=[material]
        )
        evaluation_list = EvaluationList(number="ОЦ-1", date=date(2026, 9, 10))
        evaluation_list.evaluations.append(evaluation)
        session.add(evaluation_list)
        linked_source = Source(
            id=uuid.uuid4(), index="SRC-L", type=0, materials=[material]
        )
        orphan_source = Source(id=uuid.uuid4(), index="SRC-O", type=0)
        session.add_all([linked_source, orphan_source])
        session.commit()

        def resolved(entity_name: str, entity_pk: str):
            change = Change(entity_name=entity_name, entity_pk=entity_pk)
            return branches_for_change(session, change)

        material_change = _changes_for(session, "ScientificMaterial")[0]
        assert branches_for_change(session, material_change) == {"FIL001"}

        department = session.query(Department).one()
        assert resolved("Department", str(department.id)) == {"FIL001"}
        employee = session.query(Employee).one()
        assert resolved("Employee", str(employee.id)) == {"FIL001"}
        assert resolved("Evaluation", str(evaluation.id)) == {"FIL001"}
        assert resolved("EvaluationList", str(evaluation_list.id)) == {"FIL001"}
        assert resolved("Source", str(linked_source.id)) == {"FIL001"}
        assert resolved("Source", str(orphan_source.id)) == set()
        assert resolved("Country", "RUS") is None  # справочник — каждому
        assert resolved("TerritorialUnit", "MSK") is None


def test_added_task_branch_scope(db_manager: DatabaseManager) -> None:
    """Назначение задачи атрибутируется по узлу: филиал, регион, ОШС."""
    with db_manager.get_session() as session:
        _setup_two_branches(session)
        department = session.query(Department).one()
        group = WorkingGroup(name="Группа", department_id=department.id)
        session.add(group)
        session.flush()
        employee = department.employees[0]
        task = ScientificTask(
            id="TASK-1", name="Задача", type=1, start_date=date(2026, 1, 1)
        )
        session.add(task)
        session.flush()

        def resolved(node_type: str, node_id: str):
            assignment = AddedTask(
                task_id=task.id, node_type=node_type, node_id=str(node_id)
            )
            session.add(assignment)
            session.flush()
            result = branches_for_change(session, Change(entity_name="AddedTask", entity_pk=str(assignment.id)))
            session.delete(assignment)
            session.flush()
            return result

        assert resolved(NODE_BRANCH, "FIL002") == {"FIL002"}
        assert resolved(NODE_REGION, "MSK") == {"FIL001", "FIL002"}
        assert resolved(NODE_DEPARTMENT, department.id) == {"FIL001"}
        assert resolved(NODE_WORKGROUP, group.id) == {"FIL001"}
        assert resolved(NODE_EMPLOYEE, employee.id) == {"FIL001"}


def test_pending_branch_ids(db_manager: DatabaseManager) -> None:
    with db_manager.get_session() as session:
        _setup_two_branches(session)
        assert pending_branch_ids(session) == {"FIL001", "FIL002"}

        # После пометки изменений FIL001 экспортированными остаётся FIL002
        for change in session.query(Change).all():
            resolved = branches_for_change(session, change)
            if resolved == {"FIL001"}:
                change.exported_at = datetime(2026, 9, 20)
        session.commit()
        assert pending_branch_ids(session) == {"FIL002"}


# --- экспорт по филиалам ---


def test_export_for_branches_creates_per_branch_archives(
    db_manager: DatabaseManager, tmp_path: Path
) -> None:
    storage = _storage(tmp_path)
    with db_manager.get_session() as session:
        _setup_two_branches(session)
        service = ExportService(
            session, storage, role=Role.HEAD_OFFICE.value, branch_id=None
        )
        outputs = service.export_for_branches(["FIL001", "FIL002"])
        session.commit()

        assert len(outputs) == 2
        names = sorted(path.name for path in outputs)
        assert re.fullmatch(
            r"\d{4}-\d{2}-\d{2}_\d{2}_\d{2} для Ф-1\.zip", names[0]
        ), names
        assert re.fullmatch(
            r"\d{4}-\d{2}-\d{2}_\d{2}_\d{2} для Ф-2\.zip", names[1]
        ), names

        by_branch = {}
        for output in outputs:
            data = _read_json(output, "export.json")
            for record in data.get("ScientificMaterial", {}).values():
                by_branch.setdefault(record["branch_id"], set()).add(record["name"])

        assert set(by_branch) == {"FIL001", "FIL002"}
        assert len(by_branch["FIL001"]) == 2
        assert len(by_branch["FIL002"]) == 1
        # Справочники (страны) — в каждом архиве.
        for output in outputs:
            assert "Country" in _read_json(output, "export.json")

        # Все изменения помечены экспортированными.
        assert all(
            change.exported_at is not None
            for change in session.query(Change).all()
        )


def test_export_for_branches_scopes_personal_references(
    db_manager: DatabaseManager, tmp_path: Path
) -> None:
    """В архив филиала — только его ТЕ, его запись и его задачи.

    Общие справочники (страны и пр.) уходят целиком; задачи без назначения
    филиалу не попадают в его архив.
    """
    storage = _storage(tmp_path)
    with db_manager.get_session() as session:
        _setup_two_branches(session)
        session.add(TerritorialUnit(id="SPB", name="Санкт-Петербург"))
        assigned = ScientificTask(
            id="TASK-1", name="Задача филиала 1", type=1, start_date=date(2026, 1, 1)
        )
        foreign = ScientificTask(
            id="TASK-2", name="Чужая задача", type=1, start_date=date(2026, 1, 1)
        )
        session.add_all([assigned, foreign])
        session.flush()
        session.add(
            AddedTask(task_id="TASK-1", node_type=NODE_BRANCH, node_id="FIL001")
        )
        session.commit()

        service = ExportService(
            session, storage, role=Role.HEAD_OFFICE.value, branch_id=None
        )
        outputs = service.export_for_branches(["FIL001", "FIL002"])
        session.commit()

    by_branch = {}
    for output in outputs:
        data = _read_json(output, "export.json")
        short = "Ф-1" if "Ф-1" in output.name else "Ф-2"
        by_branch[short] = data

    first = by_branch["Ф-1"]
    assert set(first.get("Branch", {})) == {"FIL001"}
    assert set(first.get("TerritorialUnit", {})) == {"MSK"}
    assert set(first.get("ScientificTask", {})) == {"TASK-1"}
    assert set(first.get("Country", {})) == {"RUS"}  # общий справочник целиком

    second = by_branch["Ф-2"]
    assert set(second.get("Branch", {})) == {"FIL002"}
    assert set(second.get("TerritorialUnit", {})) == {"MSK"}
    assert "TASK-1" not in second.get("ScientificTask", {})
    assert "TASK-2" not in second.get("ScientificTask", {})


def test_export_for_single_branch_keeps_other_branch_pending(
    db_manager: DatabaseManager, tmp_path: Path
) -> None:
    storage = _storage(tmp_path)
    with db_manager.get_session() as session:
        _setup_two_branches(session)
        service = ExportService(
            session, storage, role=Role.HEAD_OFFICE.value, branch_id=None
        )
        outputs = service.export_for_branches(["FIL001"])
        session.commit()
        assert len(outputs) == 1

        pending_changes = [
            change
            for change in session.query(Change).all()
            if change.exported_at is None
        ]
        assert pending_changes, "изменения FIL002 должны остаться неэкспортированными"
        for change in pending_changes:
            # None — справочники (запись чужого филиала остаётся ждать
            # его собственного архива)
            assert branches_for_change(session, change) in (
                {"FIL002"},
                set(),
                None,
            )

        # Следующий экспортирует только FIL002: общие справочники уже ушли,
        # в архиве — его материал, его запись и его территориальная единица
        # (её изменение поглощено первым архивом и дозабрано из журнала).
        outputs = service.export_for_branches(["FIL002"])
        session.commit()
        data = _read_json(outputs[0], "export.json")
        assert set(data) == {"ScientificMaterial", "Branch", "TerritorialUnit"}
        assert set(data["Branch"]) == {"FIL002"}
        assert set(data["TerritorialUnit"]) == {"MSK"}


def test_meta_summary_counts_operations(
    db_manager: DatabaseManager, tmp_path: Path
) -> None:
    storage = _storage(tmp_path)
    with db_manager.get_session() as session:
        _setup_two_branches(session)
        # Одно изменение справочника после наполнения: правка страны.
        # Сначала «экспортируем» создание, чтобы правка стала отдельным
        # изменением (иначе операции сливаются в одну запись CREATE).
        country_change = _changes_for(session, "Country")[0]
        country_change.exported_at = datetime(2026, 9, 15)
        country = session.query(Country).one()
        country.name = "Российская Федерация"
        session.commit()

        service = ExportService(
            session, storage, role=Role.HEAD_OFFICE.value, branch_id=None
        )
        output = service.export_for_branches(["FIL001"])[0]
        session.commit()

        meta = _read_json(output, "meta.json")
        summary = meta["summary"]
        assert summary["scientific_materials"] == {"added": 2, "updated": 0, "deleted": 0}
        # Создание страны уже «экспортировано» — в архиве только правка.
        assert summary["countries"] == {"added": 0, "updated": 1, "deleted": 0}
        assert summary["departments"] == {"added": 1, "updated": 0, "deleted": 0}
        assert "pack_id" not in meta and "pack_version" not in meta


def test_export_branch_names_archive_and_marks_all(
    db_manager: DatabaseManager, tmp_path: Path
) -> None:
    storage = _storage(tmp_path)
    with db_manager.get_session() as session:
        _setup_two_branches(session)
        service = ExportService(
            session,
            storage,
            role=Role.BRANCH.value,
            branch_id="FIL001",
        )
        output = service.export_branch()
        session.commit()

        assert re.fullmatch(
            r"\d{4}-\d{2}-\d{2}_\d{2}_\d{2} от Ф-1\.zip", output.name
        ), output.name
        data = _read_json(output, "export.json")
        # Филиал отправляет все неэкспортированные изменения базы,
        # включая документы других филиалов тестового набора.
        assert {
            record["branch_id"] for record in data["ScientificMaterial"].values()
        } == {"FIL001", "FIL002"}
        assert all(
            change.exported_at is not None
            for change in session.query(Change).all()
        )


def test_export_for_branches_rejects_branch_role(
    db_manager: DatabaseManager, tmp_path: Path
) -> None:
    storage = _storage(tmp_path)
    with db_manager.get_session() as session:
        _setup_two_branches(session)
        service = ExportService(
            session, storage, role=Role.BRANCH.value, branch_id="FIL001"
        )
        with pytest.raises(ExportError):
            service.export_for_branches(["FIL001"])


def test_archive_filename_sanitizes_unsafe_chars() -> None:
    name = archive_filename("2026-11-18_12_00", "для", 'Ф/1:*?"<>|')
    assert name == "2026-11-18_12_00 для Ф_1_______.zip", name


# --- missing.json и запросы контрагенту ---


def test_export_includes_missing_json_and_clears_requests(
    db_manager: DatabaseManager, tmp_path: Path
) -> None:
    storage = _storage(tmp_path)
    with db_manager.get_session() as session:
        _setup_two_branches(session)
        session.add(
            MissingRequest(entity_name="ScientificMaterial", entity_pk=str(uuid.uuid4()))
        )
        session.add(
            MissingRequest(
                branch_id="FIL001",
                entity_name="Telegram",
                entity_pk=str(uuid.uuid4()),
            )
        )
        session.commit()
        assert session.query(MissingRequest).count() == 2

        service = ExportService(
            session,
            storage,
            role=Role.BRANCH.value,
            branch_id="FIL001",
        )
        output = service.export_branch()
        session.commit()

        missing = _read_json(output, "missing.json")
        assert len(missing) == 2
        assert {row["entity_name"] for row in missing} == {
            "ScientificMaterial",
            "Telegram",
        }
        assert any(row["branch_id"] == "FIL001" for row in missing)
        assert any(row["branch_id"] is None for row in missing)
        # Таблица очищена после формирования запроса.
        assert session.query(MissingRequest).count() == 0


# --- анализ импорта ---


def _write_archive(path: Path, payload: dict) -> Path:
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("export.json", json.dumps(payload, ensure_ascii=False))
    return path


def test_analyze_archive_marks_entries(db_manager: DatabaseManager, tmp_path: Path) -> None:
    storage = _storage(tmp_path)
    register_change_tracking()
    db = DatabaseManager(f"sqlite:///{tmp_path / 'target.db'}")
    db.create_tables()
    with db.get_session() as session:
        session.add(TerritorialUnit(id="MSK", name="Москва"))
        session.add(
            Branch(id="FIL001", name="Филиал", short_name="Ф-1", territorial_unit_id="MSK")
        )
        existing = ScientificMaterial(
            type=0,
            outgoing_number="ИСХ-1",
            outgoing_date=date(2026, 1, 1),
            name="Существующий",
            branch_id="FIL001",
        )
        session.add(existing)
        session.commit()

        ok_pk = str(uuid.uuid4())
        delete_pk = str(uuid.uuid4())
        missing_required_pk = str(uuid.uuid4())
        missing_dep_pk = str(uuid.uuid4())
        update_pk = str(existing.id)
        archive = _write_archive(
            tmp_path / "incoming.zip",
            {
                "ScientificMaterial": {
                    ok_pk: {
                        "type": 0,
                        "outgoing_number": "1",
                        "outgoing_date": "2026-01-01",
                        "name": "Новый",
                        "branch_id": "FIL001",
                    },
                    missing_required_pk: {"type": 0, "name": "Без номера"},
                    missing_dep_pk: {
                        "type": 0,
                        "outgoing_number": "2",
                        "outgoing_date": "2026-01-02",
                        "name": "Чужой филиал",
                        "branch_id": "FIL404",
                    },
                    delete_pk: {"deleted": True},
                    # Изменение существующей записи без обязательных полей:
                    # для update проверка обязательных полей не выполняется.
                    update_pk: {"comment": "Уточнённый комментарий"},
                },
                "UnknownEntity": {"k1": {}},
            },
        )

        service = ImportService(
            session, storage, Role.HEAD_OFFICE.value, None
        )
        analysis = service.analyze_archive(archive)
        entries = {(e["pk"]): e for e in analysis["entries"]}

        assert entries[ok_pk]["status"] == "ok"
        assert entries[ok_pk]["operation"] == "create"

        assert entries[update_pk]["status"] == "ok"
        assert entries[update_pk]["operation"] == "update"

        assert entries[delete_pk]["status"] == "warning"
        assert entries[delete_pk]["operation"] == "delete"

        assert entries[missing_required_pk]["status"] == "error"
        assert "обязательные поля" in entries[missing_required_pk]["reason"]

        assert entries[missing_dep_pk]["status"] == "error"
        assert "не найдены зависимости" in entries[missing_dep_pk]["reason"]

        unknown = entries["k1"]
        assert unknown["status"] == "error"
        assert unknown["entity_name"] == "UnknownEntity"

        # Запросы контрагенту: только «не найден»-записи.
        recorded = service.record_missing_requests(list(entries.values()))
        assert recorded == 1
        request = session.query(MissingRequest).one()
        assert request.entity_name == "ScientificMaterial"
        assert request.entity_pk == missing_dep_pk
        assert request.branch_id is None  # головной офис

        # Импорт с исключением «красных» и «жёлтых»: зелёные применяются.
        exclude = {
            (e["entity_name"], e["pk"])
            for e in entries.values()
            if e["status"] in ("warning", "error")
        }
        result = service.import_archive(archive, exclude=exclude)
        assert result["imported"] == 2
        # Пропущены: warning + 2 error по известным сущностям;
        # неизвестная сущность игнорируется молча (до проверки exclude).
        assert result["skipped"] == 3
        material = session.get(ScientificMaterial, uuid.UUID(ok_pk))
        assert material is not None
        assert material.name == "Новый"
        assert session.get(ScientificMaterial, uuid.UUID(missing_dep_pk)) is None
        updated = session.get(ScientificMaterial, uuid.UUID(update_pk))
        assert updated.comment == "Уточнённый комментарий"
        session.commit()
    db.close()


def test_record_missing_requests_sets_branch_for_branch_role(
    db_manager: DatabaseManager, tmp_path: Path
) -> None:
    storage = _storage(tmp_path)
    with db_manager.get_session() as session:
        _setup_two_branches(session)
        session.commit()
        service = ImportService(
            session, storage, Role.BRANCH.value, "FIL001"
        )
        entries = [
            {
                "entity_name": "ScientificMaterial",
                "pk": str(uuid.uuid4()),
                "status": "error",
                "reason": "не найдены зависимости: branch_id",
            },
            {
                "entity_name": "ScientificMaterial",
                "pk": str(uuid.uuid4()),
                "status": "error",
                "reason": "пропущены обязательные поля: name",
            },
            {
                "entity_name": "ScientificMaterial",
                "pk": str(uuid.uuid4()),
                "status": "ok",
                "reason": "",
            },
        ]
        assert service.record_missing_requests(entries) == 1
        request = session.query(MissingRequest).one()
        assert request.branch_id == "FIL001"


def test_analyze_archive_of_real_export_is_all_ok(
    db_manager: DatabaseManager, tmp_path: Path
) -> None:
    storage = _storage(tmp_path)
    target = DatabaseManager(f"sqlite:///{tmp_path / 'target.db'}")
    target.create_tables()
    try:
        with db_manager.get_session() as session:
            _setup_two_branches(session)
            service = ExportService(session, storage)
            output = service.export()
            session.commit()

        with target.get_session() as session:
            service = ImportService(session, storage, Role.HEAD_OFFICE.value, None)
            analysis = service.analyze_archive(output)
            assert analysis["entries"]
            assert all(
                entry["status"] == "ok" for entry in analysis["entries"]
            ), [e for e in analysis["entries"] if e["status"] != "ok"]
    finally:
        target.close()


def test_import_preview_dialog_renders_entries() -> None:
    """Превью импорта отображает записи со статусами и отдаёт ключи-исключения."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PyQt5.QtWidgets import QApplication

    from internal_correspondence.gui.exchange_dialogs import ImportPreviewDialog

    app = QApplication.instance() or QApplication([])
    entries = [
        {
            "entity_name": "ScientificMaterial",
            "entity_label": "Научный материал",
            "pk": "pk-1",
            "operation": "create",
            "status": "ok",
            "reason": "",
        },
        {
            "entity_name": "ScientificMaterial",
            "entity_label": "Научный материал",
            "pk": "pk-2",
            "operation": "delete",
            "status": "warning",
            "reason": "запись для удаления не найдена",
        },
        {
            "entity_name": "Telegram",
            "entity_label": "Телеграмма",
            "pk": "pk-3",
            "operation": "update",
            "status": "error",
            "reason": "не найдены зависимости",
        },
    ]
    dialog = ImportPreviewDialog(entries)
    assert dialog._table.rowCount() == 3
    # Текст статусов заполнен для всех строк (регрессия: строка словаря
    # не должна вызываться как callable).
    for row in range(3):
        assert dialog._table.item(row, 3).text()
    assert dialog.excluded_keys(entries) == {
        ("ScientificMaterial", "pk-2"),
        ("Telegram", "pk-3"),
    }
    dialog.close()


def test_import_archive_reports_progress(db_manager: DatabaseManager, tmp_path: Path) -> None:
    """Импорт сообщает о прогрессе: по одному сигналу на каждую запись пакета."""
    storage = _storage(tmp_path)
    with db_manager.get_session() as session:
        session.add(TerritorialUnit(id="MSK", name="Москва"))
        session.add(
            Branch(id="FIL001", name="Филиал", short_name="Ф-1", territorial_unit_id="MSK")
        )
        session.commit()

        payload = {
            "TerritorialUnit": {
                "MSK": {"name": "Москва (уточнено)"},
            },
            "ScientificMaterial": {
                str(uuid.uuid4()): {
                    "type": 0,
                    "outgoing_number": "1",
                    "outgoing_date": "2026-01-01",
                    "name": "Новый",
                    "branch_id": "FIL001",
                },
                str(uuid.uuid4()): {"deleted": True},
            },
        }
        archive = _write_archive(tmp_path / "incoming.zip", payload)

        calls = []
        service = ImportService(
            session,
            storage,
            Role.HEAD_OFFICE.value,
            progress_cb=lambda current, total, entity: calls.append(
                (current, total, entity)
            ),
        )
        result = service.import_archive(archive)
        session.commit()

        total_records = sum(len(entries) for entries in payload.values())
        assert len(calls) == total_records
        assert calls[0][0] == 1 and calls[-1][0] == total_records
        assert all(call[1] == total_records for call in calls)
        # Пояснение — имя сущности обрабатываемой записи
        assert calls[0][2] == "TerritorialUnit"
        assert {call[2] for call in calls[1:]} == {"ScientificMaterial"}
        assert result["imported"] == 2  # update ТУ + create материала

        # Без обработчика импорт работает как раньше
        second = _write_archive(
            tmp_path / "incoming2.zip",
            {
                "ScientificMaterial": {
                    str(uuid.uuid4()): {
                        "type": 0,
                        "outgoing_number": "2",
                        "outgoing_date": "2026-01-02",
                        "name": "Ещё один",
                        "branch_id": "FIL001",
                    },
                },
            },
        )
        service = ImportService(session, storage, Role.HEAD_OFFICE.value)
        result = service.import_archive(second)
        session.commit()
        assert result["imported"] == 1


def test_import_writes_manifest_of_restored_files(
    db_manager: DatabaseManager, tmp_path: Path
) -> None:
    """Импорт сохраняет в манифест UUID записей FileRecord восстановленных файлов."""
    from internal_correspondence.importexport.import_service import (
        LAST_IMPORT_MANIFEST,
        read_import_manifest,
    )

    storage = _storage(tmp_path)
    file_id = uuid.uuid4()
    with db_manager.get_session() as session:
        session.add(
            FileRecord(
                id=file_id, path="Файлы/Документы", name="report", extension="txt"
            )
        )
        session.commit()
    archive = tmp_path / "with_files.zip"
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("export.json", json.dumps({"Branch": {}}))
        zf.writestr(f"files/{file_id}/report.txt", "содержимое")

    with db_manager.get_session() as session:
        service = ImportService(session, storage, Role.HEAD_OFFICE.value)
        result = service.import_archive(archive)
        session.commit()

    assert result["files"] == [str(file_id)]
    assert (storage / "Файлы" / "Документы" / "report.txt").exists()
    # Манифест перечитывается и содержит тот же первичный ключ
    assert read_import_manifest(storage) == [str(file_id)]
    assert (storage / LAST_IMPORT_MANIFEST).exists()


def test_import_removes_tmp_import_directory(
    db_manager: DatabaseManager, tmp_path: Path
) -> None:
    """После анализа и импорта временная папка tmp_import не остаётся в хранилище."""
    storage = _storage(tmp_path)
    # Остатки прерванного прошлого запуска
    stale = storage / "tmp_import" / "stale-session"
    stale.mkdir(parents=True)
    (stale / "leftover.txt").write_text("мусор", encoding="utf-8")

    with db_manager.get_session() as session:
        session.add(TerritorialUnit(id="MSK", name="Москва"))
        session.commit()
        archive = _write_archive(
            tmp_path / "incoming.zip",
            {"TerritorialUnit": {"MSK": {"name": "Москва (уточнено)"}}},
        )
        service = ImportService(session, storage, Role.HEAD_OFFICE.value)

        service.analyze_archive(archive)
        assert (storage / "tmp_import").exists() is False
        assert stale.exists() is False  # остатки прошлых запусков тоже удалены

        service.import_archive(archive)
        session.commit()
        assert (storage / "tmp_import").exists() is False
