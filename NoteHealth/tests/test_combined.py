import sys
from types import SimpleNamespace
from contextlib import nullcontext
from laptop_eval import windows_fallback as fallback
from setup_vision import valid


def test_fallback_skips_placeholder_and_duplicate_drivers(monkeypatch):
    values = {"ProcessorNameString":"Example CPU", "SystemProductName":"System Product Name",
              "DriverDesc":"Example GPU"}
    registry = SimpleNamespace(HKEY_LOCAL_MACHINE=0, OpenKey=lambda *args: nullcontext(),
                               QueryValueEx=lambda key, name:(values[name], 1))
    monkeypatch.setitem(sys.modules, "winreg", registry)
    monkeypatch.setattr(fallback, "physical_disks", lambda:[{"size_gb":512}])
    result = dict(cpu=None, model=None, gpu=[], disks=[], warnings=[])
    fallback.supplement(result)
    assert result["cpu"] == "Example CPU" and result["model"] is None
    assert result["gpu"] == ["Example GPU"]
    assert result["disks"] == [{"size_gb":512}]
    assert result["warnings"]


def test_wrong_hash_never_passes_even_at_same_size(tmp_path):
    tmp = tmp_path / "model.gguf"
    tmp.write_bytes(b"bad")
    assert not valid(tmp, tmp.name, 3)
