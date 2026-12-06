"""Evidence-based telemetry interpretation, not a physical wear score.

smartctl exit bits: https://manpages.debian.org/testing/smartmontools/smartctl.8.en.html
"""
import math


def numeric(value, minimum=0, maximum=None):
    if isinstance(value, bool):
        return None
    try:
        value = float(value)
        if not math.isfinite(value) or value < minimum or (maximum is not None and value > maximum):
            return None
        return value
    except (ValueError, TypeError, OverflowError):
        return None


def summarize_smart(payload, exit_status=None):
    if not isinstance(payload, dict):
        raise ValueError('SMART JSON должен быть объектом')
    warnings, findings = [], []

    def obj(value, field):
        if value is None:
            return {}
        if not isinstance(value, dict):
            warnings.append(f'{field}: некорректный формат')
            return {}
        return value

    def field_number(value, name, maximum=None):
        result = numeric(value, maximum=maximum)
        if value is not None and result is None:
            warnings.append(f'{name}: некорректное значение')
        return result

    def finding(code, severity, value, message):
        findings.append(dict(code=code, severity=severity, value=value, message=message))

    status = obj(payload.get('smart_status'), 'smart_status').get('passed')
    if status is not None and type(status) is not bool:
        warnings.append('SMART passed должен быть true/false')
        status = None
    nvme = obj(payload.get('nvme_smart_health_information_log'), 'NVMe')
    smartctl = obj(payload.get('smartctl'), 'smartctl')
    code = exit_status if exit_status is not None else smartctl.get('exit_status')
    if code is not None and (type(code) is not int or not 0 <= code <= 255):
        warnings.append('Некорректный код завершения smartctl')
        code = None
    if code is not None:
        if code & 7:
            warnings.append('Часть команд SMART не выполнена: доступ, устройство или ошибка чтения')
        for bit, severity, message in [
            (3, 'critical', 'smartctl сообщает об отказе общей проверки SMART'),
            (4, 'critical', 'Порог предаварийного ATA-атрибута достигнут'),
            (5, 'warning', 'В прошлом ATA-атрибут достигал порога; требуется проверка истории'),
            (6, 'warning', 'В журнале устройства есть ошибки; это не доказывает текущую поломку'),
            (7, 'warning', 'В журнале самотестирования есть ошибки')]:
            if code & (1 << bit):
                finding(f'exit_bit_{bit}', severity, True, message)
    if status is False:
        finding('smart_failed', 'critical', False, 'Общая проверка SMART сообщает о проблеме')
    critical = field_number(nvme.get('critical_warning'), 'NVMe critical_warning', 255)
    if critical is not None and not critical.is_integer():
        warnings.append('NVMe critical_warning должен быть целым')
        critical = None
    if critical:
        finding('nvme_critical_warning', 'critical', int(critical), 'Контроллер NVMe выставил критическое предупреждение')
    used = field_number(nvme.get('percentage_used'), 'NVMe percentage_used', 255)
    if used is not None and used >= 100:
        finding('nvme_endurance', 'warning', used, 'Оценочный ресурс записи достиг 100%; это не процент износа всего устройства')
    media = field_number(nvme.get('media_errors'), 'NVMe media_errors')
    if media:
        finding('nvme_media_errors', 'warning', media, 'Зарегистрированы ошибки целостности данных NVMe; проверьте динамику')
    spare = field_number(nvme.get('available_spare'), 'NVMe available_spare', 100)
    threshold = field_number(nvme.get('available_spare_threshold'), 'NVMe available_spare_threshold', 100)
    if spare is not None and threshold is not None and spare < threshold:
        finding('nvme_spare', 'warning', spare, f'Резерв NVMe ниже порога контроллера {threshold:g}%')
    attrs = obj(payload.get('ata_smart_attributes'), 'ATA').get('table', [])
    if not isinstance(attrs, list):
        warnings.append('Таблица ATA повреждена')
        attrs = []
    for item in attrs:
        attr = obj(item, 'ATA attribute')
        attr_id = attr.get('id')
        # These common counts are indicators, not a universal SSD wear formula.
        labels = {5: 'Переназначенные секторы', 197: 'Нестабильные секторы', 198: 'Неисправимые секторы'}
        if type(attr_id) is not int or attr_id not in (*labels, 199):
            continue
        raw = field_number(obj(attr.get('raw'), 'ATA raw').get('value'), f'ATA {attr_id}')
        if raw:
            if attr_id == 199:
                finding('ata_199', 'info', raw, 'Ошибки интерфейса CRC: возможны кабель/соединение; не оценка износа поверхности')
            else:
                finding(f'ata_{attr_id}', 'warning', raw, labels[attr_id] + ': требуется дополнительная проверка')
    risk = 'ok' if status is True else 'unknown'
    if warnings:
        risk = 'unknown'
    for level in ['warning', 'critical']:
        if any(f['severity'] == level for f in findings):
            risk = level
    temperature = obj(payload.get('temperature'), 'temperature').get('current', nvme.get('temperature'))
    temperature = numeric(temperature, minimum=-40, maximum=150)
    result = {
        'model': payload.get('model_name'), 'device': obj(payload.get('device'), 'device').get('name'),
        'capacity_bytes': numeric(obj(payload.get('user_capacity'), 'capacity').get('bytes')),
        'risk': risk, 'reasons': [f['message'] for f in findings if f['severity'] != 'info'],
        'findings': findings, 'warnings': warnings, 'read_complete': not warnings,
        'exit_status': code, 'smart_passed': status, 'percentage_used': used,
        'power_on_hours': numeric(obj(payload.get('power_on_time'), 'power_on_time').get('hours', nvme.get('power_on_hours'))),
        'temperature_c': temperature, 'media_errors': media,
        'available_spare': spare, 'available_spare_threshold': threshold,
        'note': 'SMART — признаки риска, не гарантия исправности. Исторические счётчики не доказывают текущую поломку. Самотестирование диска не запускалось.'}

    if warnings and result['risk'] == 'ok':
        result['risk'] = 'unknown'
    result['read_complete'] = not warnings
    return result


def assess_inventory(batteries, smart, smart_complete=True):
    """Keep unknown readings visible; never grade the whole laptop from two sensors."""
    battery_details = []
    for index, battery in enumerate(batteries, 1):
        wear = numeric(battery.get('wear_percent'), maximum=100)
        level = 'unknown' if wear is None else 'high' if wear >= 40 else 'moderate' if wear >= 20 else 'low'
        battery_details.append({
            'battery': index, 'wear_percent': wear, 'capacity_loss': level,
            'message': 'Ёмкости недоступны или некорректны' if wear is None else f'Потеря ёмкости относительно паспортной: {wear:g}%',
            'note': 'Границы 20/40% — учебные категории потери ёмкости, не диагноз неисправности.'})
    all_wears = [b['wear_percent'] for b in battery_details]
    wear = max(all_wears) if all_wears and all(v is not None for v in all_wears) else None
    risks = [s.get('risk', 'unknown') for s in smart]
    storage = ('critical' if 'critical' in risks else 'warning' if 'warning' in risks else
               'ok' if risks and all(r == 'ok' for r in risks) and smart_complete else 'unknown')
    actions = []
    if storage == 'critical':
        actions.append('Сохраните важные данные на другом носителе; до нагрузочных тестов проверьте накопитель.')
    elif storage == 'warning':
        actions.append('Проверьте резервную копию и динамику SMART; ошибки журнала могут быть историческими.')
    if any(b['capacity_loss'] == 'high' for b in battery_details):
        actions.append('Проверьте фактическую автономность: ёмкость батареи значительно ниже паспортной.')
    missing = []
    if wear is None:
        missing.append('Износ всех батарей не определён')
    if not risks or 'unknown' in risks or not smart_complete:
        missing.append('SMART всех накопителей не подтверждён')
    return {'battery': battery_details, 'storage_risk': storage, 'actions': actions, 'missing': missing,
            'valuation_inputs': {'battery_wear': wear, 'smart_risk': storage},
            'overall_score': None,
            'scope': 'Батарея и SMART. CPU, RAM, GPU, охлаждение и вся поверхность дисков этой проверкой не проверены.'}
