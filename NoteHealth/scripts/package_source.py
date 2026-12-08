"""Package committed application sources, excluding local state and historical archives."""
import hashlib
import io
import json
from pathlib import Path, PurePosixPath
import subprocess
import zipfile

REPO = Path(__file__).resolve().parents[2]


def included(name):
    path = PurePosixPath(name)
    if path.is_absolute() or '..' in path.parts or '\\' in name:
        return False
    if name not in ('README.md', '.gitignore') and not name.startswith('NoteHealth/'):
        return False
    if any(part in ('.git', '.venv', '__pycache__', '.pytest_cache', 'work') for part in path.parts):
        return False
    if path.name.startswith('.env') and path.name != '.env.example':
        return False
    return path.name != 'FILE-MANIFEST.json' and path.suffix not in ('.zip', '.joblib', '.pyc', '.log')


def create_package(archive_bytes, commit, output):
    """Use Git snapshot bytes, never uncommitted local files; output must be new."""
    entries = []
    with zipfile.ZipFile(io.BytesIO(archive_bytes)) as source:
        for info in source.infolist():
            if not info.is_dir() and included(info.filename):
                if ((info.external_attr >> 16) & 0o170000) == 0o120000:
                    raise ValueError('Символические ссылки не поддерживаются: ' + info.filename)
                entries.append((info.filename, source.read(info)))
    required = {'NoteHealth/app.py', 'NoteHealth/Start-All.cmd', 'NoteHealth/requirements.txt'}
    if not required.issubset({name for name, _ in entries}):
        raise ValueError('В снимке отсутствуют обязательные файлы приложения')
    manifest = {'commit': commit, 'source': 'git HEAD snapshot', 'files': [
        {'path': name, 'bytes': len(data), 'sha256': hashlib.sha256(data).hexdigest()} for name, data in entries],
        'note': 'Зависимости и веса моделей не включены. .env, рабочие файлы и исторические ZIP исключены.'}
    output.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(output, 'x', compression=zipfile.ZIP_DEFLATED) as dest:
        for name, data in entries:
            dest.writestr(name, data)
        dest.writestr('RELEASE-MANIFEST.json', json.dumps(manifest, ensure_ascii=False, indent=2))
    return manifest


def main():
    if not (REPO / '.git').exists():
        raise ValueError('Сборка требует Git-копии проекта, а не распакованного архива. Для запуска приложения используйте Start-All.cmd.')
    commit = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=REPO, text=True).strip()
    archive = subprocess.check_output(['git', 'archive', '--format=zip', 'HEAD', 'NoteHealth', 'README.md', '.gitignore'], cwd=REPO)
    output = REPO / 'NoteHealth/work/dist' / f'NoteHealth-source-{commit[:8]}.zip'
    manifest = create_package(archive, commit, output)
    print(json.dumps({'archive': str(output), 'commit': commit, 'files': len(manifest['files']),
                      'sha256': hashlib.sha256(output.read_bytes()).hexdigest()}, ensure_ascii=True))


if __name__ == '__main__':
    main()
