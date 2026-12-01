from __future__ import annotations

import subprocess
from datetime import UTC, datetime
from pathlib import Path

import pytest

from app.services.backup_service import (
    assert_restore_target,
    build_pg_dump_command,
    build_pg_restore_command,
    connection_params,
    dump_filename,
    with_target_database,
)

URL = "postgresql://backup:pa%40ss@db.local:5433/learning_space"


def test_connection_params_decodes_credentials():
    assert connection_params(URL) == {
        "host": "db.local",
        "port": "5433",
        "user": "backup",
        "password": "pa@ss",
        "dbname": "learning_space",
    }
    with pytest.raises(ValueError):
        connection_params("mysql://host/db")
    with pytest.raises(ValueError):
        connection_params("postgresql://host")


def test_with_target_database_keeps_credentials():
    assert (
        with_target_database("postgresql://u:p@h:5433/postgres", "learning_space_test")
        == "postgresql://u:p@h:5433/learning_space_test"
    )


def test_dump_filename_is_utc_timestamped():
    moment = datetime(2026, 10, 28, 9, 5, 7, tzinfo=UTC)
    assert dump_filename(moment) == "learning-space-20261028-090507.dump"


def test_pg_dump_and_restore_commands_are_explicit():
    dump = build_pg_dump_command(URL, "data/backups/x.dump", "pg_dump")
    assert dump[0] == "pg_dump"
    assert "--format=custom" in dump
    assert dump[-2:] == ["--file", "data/backups/x.dump"]

    restore = build_pg_restore_command(URL, "x.dump", "pg_restore")
    assert restore[0] == "pg_restore"
    assert "--clean" in restore and "--if-exists" in restore
    assert restore[-1] == "x.dump"


def test_restore_only_targets_test_database_without_force():
    assert_restore_target("learning_space_test", force=False)
    with pytest.raises(ValueError):
        assert_restore_target("learning_space", force=False)
    assert_restore_target("learning_space", force=True)


def test_failed_dump_leaves_no_partial_file(monkeypatch, tmp_path):
    from app import desktop

    def fake_run(command, **_kwargs):
        Path(command[-1]).write_bytes(b"partial dump")
        raise subprocess.CalledProcessError(1, command)

    monkeypatch.setattr(desktop.subprocess, "run", fake_run)
    monkeypatch.setattr(desktop, "_pg_tool", lambda name, pg_bin: "pg_dump")
    backups = tmp_path / "backups"

    with pytest.raises(RuntimeError, match="pg_dump 执行失败"):
        desktop.run_backup(URL, backups)

    assert list(backups.iterdir()) == []
    assert desktop.backup_due(backups) is True


def test_empty_dump_is_not_accepted(monkeypatch, tmp_path):
    from app import desktop

    def fake_run(command, **_kwargs):
        Path(command[-1]).write_bytes(b"")

    monkeypatch.setattr(desktop.subprocess, "run", fake_run)
    monkeypatch.setattr(desktop, "_pg_tool", lambda name, pg_bin: "pg_dump")
    backups = tmp_path / "backups"

    with pytest.raises(RuntimeError, match="未生成有效备份"):
        desktop.run_backup(URL, backups)

    assert list(backups.iterdir()) == []


def test_successful_dump_is_renamed_atomically(monkeypatch, tmp_path):
    from app import desktop

    def fake_run(command, **_kwargs):
        Path(command[-1]).write_bytes(b"complete dump")

    monkeypatch.setattr(desktop.subprocess, "run", fake_run)
    monkeypatch.setattr(desktop, "_pg_tool", lambda name, pg_bin: "pg_dump")
    backups = tmp_path / "backups"

    output = desktop.run_backup(URL, backups)

    assert output.read_bytes() == b"complete dump"
    assert [path.name for path in backups.iterdir()] == [output.name]
    assert desktop.backup_due(backups) is False
