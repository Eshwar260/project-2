import os
from datetime import date

import pytest
from streamlit.testing.v1 import AppTest

import core

@pytest.fixture(autouse=True)
def workspace(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(core, "DB", str(tmp_path / "w.db"))

def imported():
    return core.save(core.extract(date(2025, 1, 1), date(2026, 12, 31), []), "test")

def test_first_user_only():
    core.sign_up("a", "password1")
    assert core.log_in("a", "password1") and not core.log_in("a", "nope")
    with pytest.raises(ValueError):
        core.sign_up("b", "password2")

def test_lineage_reports_and_cascade():
    src = imported()
    before = core.load(src)
    for mode in ["keep", "drop", "fill"]:
        core.clean(src, mode)
    child = core.clean(src, "fill")
    assert core.load(src).equals(before)
    assert core.datasets()[-1][1:3] == ("derived", src)
    core.record(child, "chart", "trend")
    core.record(child, "chart", "age")
    core.record(child, "chart", "outcome")
    for fmt in ["pdf", "xlsx", "html"]:
        assert len(core.export(child, fmt)) > 500
    core.delete(src)
    assert core.datasets() == [] and core.artifacts() == []
    with pytest.raises(LookupError):
        core.record(src, "analysis")

def test_ui_flow():
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "app.py")
    at = AppTest.from_file(path, default_timeout=60).run()
    at.text_input[0].input("a")
    at.text_input[1].input("password1")
    at.button[0].click().run()
    for label in ["Import healthcare data", "Create cleaned dataset", "Run descriptive statistics",
                  "Create chart", "Generate report"]:
        next(b for b in at.button if b.label == label).click().run()
        assert not at.exception and not at.error, label
