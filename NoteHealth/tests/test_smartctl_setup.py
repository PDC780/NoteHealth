from laptop_eval import smartctl_setup as setup


def test_finds_new_install_without_path_change(monkeypatch, tmp_path):
    exe = tmp_path / 'smartmontools/bin/smartctl.exe'
    exe.parent.mkdir(parents=True)
    exe.write_bytes(b'fixture')
    monkeypatch.setattr(setup.shutil, 'which', lambda _: None)
    monkeypatch.setattr(setup.sys, 'platform', 'win32')
    monkeypatch.setenv('ProgramW6432', str(tmp_path))
    assert setup.find_smartctl() == str(exe)


def test_existing_install_never_runs_installer(monkeypatch):
    monkeypatch.setattr(setup, 'find_smartctl', lambda: 'existing/smartctl')
    def forbidden(*args, **kwargs):
        raise AssertionError('No installer should run')
    monkeypatch.setattr(setup.subprocess, 'run', forbidden)
    assert setup.main() == 0


def test_failed_install_is_not_reported_ready(monkeypatch):
    monkeypatch.setattr(setup, 'find_smartctl', lambda: None)
    monkeypatch.setattr(setup.sys, 'platform', 'win32')
    monkeypatch.setattr(setup.shutil, 'which', lambda _: 'winget')
    monkeypatch.setattr(setup.subprocess, 'run', lambda *a, **k: type('Result', (), {'returncode': 1})())
    assert setup.main() == 1
