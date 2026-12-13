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
    root = ET.fromstring(text)
    result = []
    for battery in root.iter():
        if battery.tag.split('}')[-1] != 'Battery': continue
        values = {x.tag.split('}')[-1]: x.text for x in battery}
        design, full = values.get('DesignCapacity'), values.get('FullChargeCapacity')
        result.append({'design_capacity': design, 'full_charge_capacity': full, 'unit': 'mWh',
                       'cycles': values.get('CycleCount'), 'wear_percent': battery_health(design, full),
                       'source': 'powercfg batteryreport'})
    return result


def summarize_smart(payload):
    if not isinstance(payload, dict): raise ValueError('SMART JSON должен быть объектом')
    passed = payload.get('smart_status', {}).get('passed')
    nvme = payload.get('nvme_smart_health_information_log', {})
    risk = 'ok' if passed is True else 'unknown'
    reasons = []
    if passed is False or nvme.get('critical_warning', 0):
        risk = 'critical'; reasons.append('SMART failed / NVMe critical warning')
    attrs = payload.get('ata_smart_attributes', {}).get('table', [])
    for attr in attrs:
        if attr.get('id') in (5, 197, 198) and attr.get('raw', {}).get('value', 0) > 0:
            if risk != 'critical': risk = 'warning'
            reasons.append(f"ATA {attr['id']}: {attr.get('raw', {}).get('value')}")
    used = nvme.get('percentage_used')
    if isinstance(used, (float, int)) and used >= 100 and risk != 'critical':
        risk = 'warning'; reasons.append('NVMe: заявленный ресурс записи исчерпан')
    return {'model': payload.get('model_name'), 'capacity_bytes': payload.get('user_capacity', {}).get('bytes'),
            'risk': risk, 'reasons': reasons, 'percentage_used': used,
            'power_on_hours': payload.get('power_on_time', {}).get('hours'),
            'temperature_c': payload.get('temperature', {}).get('current'),
            'note': 'SMART не гарантирует отсутствие неисправностей; percentage_used — ресурс записи, не износ всего ноутбука.'}


def collect_smart():
    exe = shutil.which('smartctl')
    if not exe: return [], ['smartctl не установлен или отсутствует в PATH. SMART недоступен.']
    records, errors = [], []
    try:
        code, out = run([exe, '--scan', '-j'])
        if code != 0: return [], ['smartctl: сканирование устройств недоступно.']
        devices = json.loads(out).get('devices', [])
        for device in devices[:8]:
            args = [exe, '-a', '-j', device['name']]
            if device.get('type'): args += ['-d', device['type']]
            code, out = run(args, timeout=12)
            data = json.loads(out)
            # smartctl uses a bitmask: low 3 bits are command/device/read failures.
            if code & 7:
                errors.append(f"SMART {device['name']}: чтение неполное или нет прав")
            record = summarize_smart(data)
            if code & 7 and record['risk'] == 'ok': record['risk'] = 'unknown'
            records.append(record)
        if not devices: errors.append('smartctl не нашёл доступных устройств.')
    except (OSError, subprocess.TimeoutExpired, ValueError, KeyError, TypeError):
        errors.append('SMART недоступен: ошибка чтения, формат или тайм-аут.')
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
@{model=$c.Model;cpu=($p.Name -join ', ');gpu=@($g.Name);disks=@($d | Select-Object Model,Size,MediaType)} | ConvertTo-Json -Depth 5 -Compress"""
            code, text = run(['powershell.exe', '-NoProfile', '-NonInteractive', '-Command', script])
            if code: raise ValueError('CIM недоступен')
            payload = json.loads(text)
            result.update(model=payload.get('model'), cpu=payload.get('cpu'), gpu=payload.get('gpu', []))
            result['disks'] = [{'model': d.get('Model'), 'size_gb': round(int(d['Size']) / 10**9, 1) if d.get('Size') else None,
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
    if include_smart:
        result['smart'], errors = collect_smart()
        result['warnings'].extend(errors)
    else: result['warnings'].append('SMART не запрошен.')
    result['warnings'].append('CPU, RAM и GPU: инвентаризация, без стресс-тестов и без процента физического износа.')
    return result
