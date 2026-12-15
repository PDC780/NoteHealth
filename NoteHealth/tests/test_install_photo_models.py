"""Exercise the ZIP installer with local data and mocked HTTP responses."""
import hashlib
from io import BytesIO
from unittest.mock import patch

import pytest

import install_photo_models as setup


DATA = b"example model data"
EXPECTED = hashlib.sha256(DATA).hexdigest()
LINK = "https://example.invalid/model.gguf"


def reply(content, status=200, **headers):
    response = BytesIO(content)
    response.status = status
    response.headers = {"Content-Length": str(len(content)), **headers}
    return response


def test_replaces_lfs_pointer_and_reuses_verified_file(tmp_path):
    model = tmp_path / "model.gguf"
    model.write_bytes(b"version https://git-lfs.github.com/spec/v1\noid sha256:0000\n")
    with patch.object(setup, "urlopen", return_value=reply(DATA)) as get:
        setup.ensure_file(model, LINK, EXPECTED)
        setup.ensure_file(model, LINK, EXPECTED)
    assert model.read_bytes() == DATA
    get.assert_called_once()


@pytest.mark.parametrize("resume", [True, False])
def test_partial_download_handles_range_and_full_reply(tmp_path, resume):
    model = tmp_path / "model.gguf"
    partial = tmp_path / "model.gguf.part"
    partial.write_bytes(DATA[:4])
    result = reply(DATA[4:], 206, **{"Content-Range": "bytes 4-17/18"}) if resume else reply(DATA)
    with patch.object(setup, "urlopen", return_value=result) as get:
        setup.ensure_file(model, LINK, EXPECTED)
    assert get.call_args.args[0].get_header("Range") == "bytes=4-"
    assert model.read_bytes() == DATA and not partial.exists()


def test_bad_hash_is_never_installed(tmp_path):
    model = tmp_path / "model.gguf"
    with patch.object(setup, "urlopen", side_effect=lambda *a, **k: reply(b"wrong")), patch.object(
            setup.time, "sleep"), pytest.raises(RuntimeError, match="SHA-256"):
        setup.ensure_file(model, LINK, EXPECTED)
    assert not model.exists()


def test_preserve_local_override(tmp_path):
    model = tmp_path / "model.gguf"
    model.write_bytes(b"my custom weights")
    with patch.object(setup, "urlopen") as get, pytest.raises(RuntimeError, match="изменён"):
        setup.ensure_file(model, LINK, EXPECTED)
    assert model.read_bytes() == b"my custom weights"
    get.assert_not_called()


def test_manifest_cannot_write_outside_runtime(tmp_path):
    manifest = tmp_path / "manifest"
    manifest.write_text(EXPECTED + "  ../model.gguf", encoding="ascii")
    with patch.object(setup, "urlopen") as get, pytest.raises(ValueError):
        setup.install(tmp_path / "runtime", manifest)
    get.assert_not_called()
