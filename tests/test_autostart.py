import sys

from studykit import autostart


def test_command_for_frozen_exe(monkeypatch):
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", r"C:\Apps\study-kit.exe")
    assert autostart.command() == r'"C:\Apps\study-kit.exe"'


def test_command_from_source_uses_pythonw(monkeypatch):
    monkeypatch.delattr(sys, "frozen", raising=False)
    monkeypatch.setattr(sys, "executable", r"C:\proj\.venv\Scripts\python.exe")
    cmd = autostart.command()
    assert "pythonw.exe" in cmd
    assert cmd.endswith("-m studykit.gui")


def test_mac_login_item_is_a_launch_agent(monkeypatch, tmp_path):
    import plistlib

    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(autostart.Path, "home", classmethod(lambda cls: tmp_path))
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", "/Applications/study-kit.app/Contents/MacOS/study-kit")
    assert autostart.supported() and autostart.label() == "Start with Mac"
    assert not autostart.is_enabled()
    autostart.enable()
    assert autostart.is_enabled()
    data = plistlib.loads(autostart.mac_plist_path().read_bytes())
    assert data["RunAtLoad"] is True
    assert data["ProgramArguments"] == ["/usr/bin/open", "-a", "/Applications/study-kit.app"]
    autostart.disable()
    autostart.disable()  # twice is fine
    assert not autostart.is_enabled()


def test_mac_from_source_runs_python(monkeypatch):
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.delattr(sys, "frozen", raising=False)
    assert autostart.mac_arguments()[-2:] == ["-m", "studykit.gui"]
