import pytest


@pytest.fixture(autouse=True)
def isolated_data(tmp_path, monkeypatch):
    """No test may ever touch the real data file (lectures, exams, settings of the person
    who runs the tests). Tests that need their own file simply set the variable again."""
    monkeypatch.setenv("STUDYKIT_DATA", str(tmp_path / "isolated-data.json"))
