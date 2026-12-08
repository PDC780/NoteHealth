import hashlib
import io
import json
import zipfile
import pytest
from scripts.package_source import included, create_package


def test_unpacked_copy_cannot_use_an_unrelated_parent_repository(monkeypatch, tmp_path):
    from scripts import package_source
    monkeypatch.setattr(package_source, 'REPO', tmp_path)
    with pytest.raises(ValueError, match='Git-копии'):
        package_source.main()


@pytest.mark.parametrize('name', ['NoteHealth/.env', 'NoteHealth/.env.local', 'NoteHealth/work/secret.txt',
    'NoteHealth/.venv/file', 'NoteHealth/data/model.joblib', 'NoteHealth-Final.zip', '../README.md',
    '/README.md', 'NoteHealth/FILE-MANIFEST.json', 'OtherProject/file.py', 'NoteHealth/../secret'])
def test_exclude_local_and_unrelated_files(name):
    assert not included(name)


def test_snapshot_manifest_and_no_overwrite(tmp_path):
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, 'w') as archive:
        for name in ['NoteHealth/app.py', 'NoteHealth/Start-All.cmd', 'NoteHealth/requirements.txt', 'NoteHealth/.env.example', 'NoteHealth/.env']:
            archive.writestr(name, 'synthetic fixture')
    output = tmp_path / 'source.zip'
    result = create_package(stream.getvalue(), 'synthetic-commit', output)
    with zipfile.ZipFile(output) as archive:
        assert 'NoteHealth/.env' not in archive.namelist()
        assert 'NoteHealth/.env.example' in archive.namelist()
        manifest = json.loads(archive.read('RELEASE-MANIFEST.json'))
        assert manifest == result
        for entry in manifest['files']:
            assert hashlib.sha256(archive.read(entry['path'])).hexdigest() == entry['sha256']
    with pytest.raises(FileExistsError):
        create_package(stream.getvalue(), 'synthetic-commit', output)
