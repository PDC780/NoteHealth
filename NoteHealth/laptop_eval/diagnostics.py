"""Read-only OS probes. Missing telemetry is None, never zero wear."""
import json
import math
import platform
from pathlib import Path
import shutil
import subprocess
import tempfile
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
import psutil


def run(args, timeout=20):
    result = subprocess.run(args, capture_output=True, timeout=timeout,
                            creationflags=0x08000000 if platform.system() == 'Windows' else 0)
    return result.returncode, result.stdout.decode('utf-8-sig', errors='replace')


def battery_health(design, full):
    try:
        design, full = float(design), float(full)
        if not math.isfinite(design) or not math.isfinite(full) or design <= 0 or full <= 0 or full > design * 1.3:
            return None
        return round(max(0, min(100, 100 * (1 - full / design))), 2)
    except (TypeError, ValueError):
        return None


def parse_battery_xml(text):
    if '<!DOCTYPE' in text.upper() or '<!ENTITY' in text.upper():
        raise ValueError('XML с DTD или сущностями не поддерживается')
    root = ET.fromstring(text)
    result = []
    for battery in root.iter():
        if battery.tag.split('}')[-1] != 'Battery': continue
        values = {x.tag.split('}')[-1]: x.text for x in battery}
        design, full = values.get('DesignCapacity'), values.get('FullChargeCapacity')
        result.append({'design_capacity': design, 'full_charge_capacity': full, 'unit': 'mWh',
                       'cycles': values.get('CycleCount'), 'wear_percent': battery_health(design, full),
                       'source': 'powercfg batteryreport',
                       'note': 'Ёмкость полной зарядки — оценка контроллера, не результат теста автономности.'})
    return result


# Public import retained for existing callers.
from .health import summarize_smart, assess_inventory
from .smartctl_setup import find_smartctl


def collect_smart():
    exe = find_smartctl()
    if not exe:
        return [], ['smartctl не установлен или отсутствует в PATH. SMART недоступен.']
    records, errors = [], []
    try:
        code, out = run([exe, '--scan', '-j'])
        if code != 0:
            return [], ['smartctl: сканирование устройств недоступно.']
        devices = json.loads(out).get('devices', [])
        if not isinstance(devices, list):
            raise ValueError('Некорректный список устройств')
    except (OSError, subprocess.TimeoutExpired, ValueError, AttributeError):
        return [], ['SMART: не удалось получить список устройств.']
    for device in devices[:8]:
        name = device.get('name') if isinstance(device, dict) else None
        try:
            if not isinstance(name, str) or not name or name.startswith('-'):
                raise ValueError('Некорректное имя устройства')
            args = [exe, '-a', '-j']
            if device.get('type'):
                args += ['-d', device['type']]
            args.append(name)
            code, out = run(args, timeout=12)
            record = summarize_smart(json.loads(out), exit_status=code)
            record.update(device=name, source='local_smartctl')
            if record['warnings']:
                errors.append(f'SMART {name}: чтение неполное или неверный формат')
            records.append(record)
        except (OSError, subprocess.TimeoutExpired, ValueError, KeyError, TypeError):
            errors.append(f'SMART {name or "устройство"}: ошибка чтения или тайм-аут')
            records.append({'device': name, 'risk': 'unknown', 'read_complete': False,
                            'reasons': [], 'findings': [], 'warnings': ['Не удалось прочитать SMART'],
                            'source': 'local_smartctl'})
    if not devices:
        errors.append('smartctl не нашёл доступных устройств.')
    if len(devices) > 8:
        errors.append('Проверены только первые 8 устройств; покрытие неполное.')
    return records, errors


def collect(include_smart=False):
    result = {'collected_at': datetime.now(timezone.utc).isoformat(), 'os': platform.platform(),
              'cpu': platform.processor() or None, 'ram_gb': round(psutil.virtual_memory().total / 2**30, 1),
              'model': None, 'gpu': [], 'disks': [], 'batteries': [], 'smart': [], 'warnings': []}
    try:
        if platform.system() == 'Windows':
            script = """[Console]::OutputEncoding=[Text.UTF8Encoding]::new();
$ErrorActionPreference='Stop';
$c=Get-CimInstance Win32_ComputerSystem;
$p=Get-CimInstance Win32_Processor;
$g=Get-CimInstance Win32_VideoController;
$d=Get-CimInstance Win32_DiskDrive;
@{model=$c.Model;cpu=($p.Name -join ', ');gpu=@($g.Name);disks=@($d | Select-Object Model,Size,MediaType,InterfaceType)} | ConvertTo-Json -Depth 5 -Compress"""
            code, text = run(['powershell.exe', '-NoProfile', '-NonInteractive', '-Command', script])
            if code: raise ValueError('CIM недоступен')
            payload = json.loads(text)
            result.update(model=payload.get('model'), cpu=payload.get('cpu'), gpu=payload.get('gpu', []))
            result['disks'] = [{'model': d.get('Model'), 'size_gb': round(int(d['Size']) / 10**9, 1) if d.get('Size') else None,
                                'external': d.get('InterfaceType') == 'USB' or 'external' in str(d.get('MediaType')).lower(),
                                'type': 'unknown', 'os_media_type': d.get('MediaType')} for d in payload.get('disks', [])]
        elif platform.system() == 'Linux':
            model_path = Path('/sys/class/dmi/id/product_name')
            if model_path.exists(): result['model'] = model_path.read_text().strip()
            cpu_path = Path('/proc/cpuinfo')
            if cpu_path.exists():
                result['cpu'] = next((x.split(':', 1)[1].strip() for x in cpu_path.read_text().splitlines() if x.startswith('model name')), result['cpu'])
            code, text = run(['lsblk', '-J', '-b', '-d', '-o', 'NAME,SIZE,ROTA,MODEL,TYPE'])
            if code == 0:
                result['disks'] = [{'model': d.get('model'), 'size_gb': round(int(d['size'])/10**9, 1),
                                    'type': 'HDD' if d.get('rota') else 'SSD'}
                                   for d in json.loads(text)['blockdevices'] if d.get('type') == 'disk']
        else:
            result['warnings'].append('Расширенная диагностика этой ОС не реализована; введите характеристики вручную.')
    except (OSError, ValueError, KeyError, TypeError, subprocess.TimeoutExpired):
        if platform.system() == 'Windows':
            try:
                from .windows_fallback import supplement
                supplement(result)
            except (ImportError, OSError):
                pass
        result['warnings'].append('Не удалось полностью получить аппаратные характеристики.')
    try:
        if platform.system() == 'Windows':
            with tempfile.TemporaryDirectory() as directory:
                path = Path(directory) / 'battery.xml'
                code, _ = run(['powercfg', '/batteryreport', '/xml', '/output', str(path)])
                if code == 0 and path.exists():
                    result['batteries'] = parse_battery_xml(path.read_text(encoding='utf-8-sig'))
        elif platform.system() == 'Linux':
            for path in Path('/sys/class/power_supply').glob('BAT*'):
                for kind, unit in [('energy', 'uWh'), ('charge', 'uAh')]:
                    design, full = path / f'{kind}_full_design', path / f'{kind}_full'
                    if design.exists() and full.exists():
                        d, f = float(design.read_text()), float(full.read_text())
                        result['batteries'].append({'design_capacity': d, 'full_charge_capacity': f,
                            'unit': unit, 'wear_percent': battery_health(d, f), 'source': 'Linux sysfs'})
                        break
    except (OSError, ValueError, ET.ParseError, subprocess.TimeoutExpired):
        result['warnings'].append('Ёмкости батареи прочитать не удалось.')
    if not result['batteries']: result['warnings'].append('Паспортная/полная ёмкость батареи недоступна; заряд не используется как износ.')
    smart_errors = []
    result['windows_storage'] = []
    if platform.system() == 'Windows':
        from .windows_storage import collect_windows_storage
        result['windows_storage'], storage_errors = collect_windows_storage(run)
        result['warnings'].extend(storage_errors)
    if include_smart:
        result['smart'], smart_errors = collect_smart()
        result['warnings'].extend(smart_errors)
    else: result['warnings'].append('SMART не запрошен.')
    result['warnings'].append('CPU, RAM и GPU: инвентаризация, без стресс-тестов и без процента физического износа.')
    internal = [d for d in result['disks'] if not d.get('external')]
    readings = result['smart']
    complete = include_smart and not smart_errors and len(readings) >= len(internal)
    if len(internal) != len(result['disks']):
        readings = internal_smart(internal, readings)
        complete = bool(internal) and len(readings) == len(internal) and all(x.get('read_complete') for x in readings)
        result['warnings'].append('Внешние диски показаны отдельно и исключены из цены ноутбука.')
    result['assessment'] = assess_inventory(result['batteries'], readings, smart_complete=complete)
    # Positive Windows status cannot substitute for complete SMART. Negative
    # evidence must nevertheless affect the price and the recommended actions.
    risks = [row['risk'] for row in result['windows_storage'] if not row.get('external')]
    for risk in ('warning', 'critical'):
        if risk in risks and result['assessment']['storage_risk'] != 'critical':
            result['assessment']['storage_risk'] = risk
            result['assessment']['valuation_inputs']['smart_risk'] = risk
    if any(risk in ('warning', 'critical') for risk in risks):
        result['assessment']['actions'].append('Windows сообщает о риске накопителя. Сохраните важные данные на другом носителе и уточните состояние диска; нагрузочные тесты не запускайте.')
    return result


def internal_smart(disks, records):
    remaining = list(records)
    selected = []
    for disk in disks:
        model = str(disk.get('model') or '').strip().casefold()
        matches = [r for r in remaining if model and str(r.get('model') or '').strip().casefold() == model]
        if len(matches) == 1:
            selected.append(matches[0])
            remaining.remove(matches[0])
    return selected
