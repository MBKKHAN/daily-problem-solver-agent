"""
Tests for SQL Migration Linter
"""

import os
import tempfile
import pytest
from main import lint_sql_content, run_linter


def test_lint_safe_sql():
    sql = "CREATE TABLE users (id INT PRIMARY KEY, email VARCHAR(255));"
    violations = lint_sql_content("V1__init.sql", sql)
    assert len(violations) == 0


def test_lint_unsafe_default_column():
    sql = "ALTER TABLE users ADD COLUMN status VARCHAR(50) DEFAULT 'active';"
    violations = lint_sql_content("V2__add_status.sql", sql)
    assert len(violations) == 1
    assert violations[0]["rule_id"] == "SQL001"
    assert violations[0]["severity"] == "ERROR"


def test_lint_unsafe_rename():
    sql = "ALTER TABLE users RENAME TO accounts;"
    violations = lint_sql_content("V3__rename.sql", sql)
    assert len(violations) == 1
    assert violations[0]["rule_id"] == "SQL004"
    assert violations[0]["severity"] == "ERROR"


def test_run_linter_directory(tmp_path):
    mig_dir = tmp_path / "migrations"
    mig_dir.mkdir()
    f = mig_dir / "V1__bad.sql"
    f.write_text("ALTER TABLE orders ADD COLUMN tax NUMERIC DEFAULT 0.0;")

    exit_code = run_linter(str(mig_dir), strict=False)
    # Default is ERROR severity for SQL001, so exit code should be 1
    assert exit_code == 1
