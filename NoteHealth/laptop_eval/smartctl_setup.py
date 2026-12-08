"""Locate smartctl without requiring a terminal restart after installation."""
import os
from pathlib import Path
import shutil
import sys
import subprocess


def find_smartctl():
    found = shutil.which('smartctl')
    if found:
        return found
    if sys.platform == 'win32':
        for root in (os.environ.get('ProgramW6432'), os.environ.get('ProgramFiles'),
                     os.environ.get('ProgramFiles(x86)'), 'C:/Program Files'):
            if root:
                candidate = Path(root) / 'smartmontools/bin/smartctl.exe'
                if candidate.is_file():
                    return str(candidate)
    return None


def main():
    if find_smartctl():
        print('SMART: компонент готов.')
        return 0
    if sys.platform != 'win32':
        print('Установите smartmontools через менеджер пакетов вашей ОС для чтения SMART.')
        return 1
    winget = shutil.which('winget')
    if not winget:
        print('Не найден winget. Установите smartmontools с https://www.smartmontools.org/ и повторите запуск.')
        return 1
    print('Установка smartmontools для чтения состояния дисков. Windows может запросить разрешение на установку.', flush=True)
    try:
        result = subprocess.run([winget, 'install', '--id', 'smartmontools.smartmontools',
                                 '--exact', '--source', 'winget', '--accept-source-agreements',
                                 '--accept-package-agreements', '--silent', '--disable-interactivity'], timeout=240)
        if result.returncode == 0 and find_smartctl():
            print('SMART: компонент установлен.')
            return 0
    except (OSError, subprocess.TimeoutExpired):
        pass
    print('SMART: установка не завершена. Повторите запуск или установите smartmontools вручную. Остальные проверки доступны.')
    return 1


if __name__ == '__main__':
    raise SystemExit(main())
