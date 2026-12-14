from dataclasses import asdict
from datetime import datetime, timezone
import json


PHOTO_CHECKLIST = ['Крышка целиком при рассеянном свете', 'Экран включён: светлый и тёмный фон',
                   'Клавиатура и тачпад сверху', 'Днище и крепёж', 'Разъёмы и петли с обеих сторон',
                   'Каждый дефект крупным планом рядом с масштабом; зарядное устройство отдельно']


def make_report(device, estimate, diagnostics, reference, cosmetic, defects, vision=None, battery_wear=None, smart_risk='unknown'):
    price = estimate['range']
    agent_note = ('Ориентир выбран ИИ внутри диапазона расчёта по предоставленным аналогам. '
                  'Исходный ориентир формулы: '+str(estimate.get('formula_recommended'))+' ₽.\n'
                  if estimate.get('agent', {}).get('applied') else '')
    if not diagnostics:
        evidence_note = 'Исходный отчёт диагностики не приложен; техническое состояние указано владельцем.'
    elif diagnostics.get('origin') == 'local_system_probe':
        evidence_note = 'Приложена локальная диагностика от ' + str(diagnostics.get('collected_at', 'неизвестной даты')) + '. Принадлежность проверяемому ноутбуку подтверждает владелец.'
    else:
        evidence_note = 'Приложен импортированный отчёт. Его актуальность и принадлежность ноутбуку программой не проверены.'
    local_note = evidence_note if diagnostics.get('origin') == 'local_system_probe' else ''
    differences = diagnostics.get('valuation_comparison', [])
    if differences:
        labels = {'battery_wear': 'износ батареи', 'smart_risk': 'риск SMART', 'model': 'модель', 'cpu': 'процессор'}
        evidence_note += ' Отличия от диагностики: ' + '; '.join(
            f'{labels[d["field"]]}: в диагностике {d["measured"]}, указано владельцем {d["declared"]}' for d in differences)
        evidence_note += '. Объяснение владельца: ' + diagnostics['override_reason']
    ad_note = evidence_note.removeprefix(local_note).strip()
    condition_label = {'unknown': 'не оценено', 'good': 'хорошее', 'minor': 'мелкие следы использования',
                       'moderate': 'заметные царапины/сколы', 'severe': 'сильные повреждения'}.get(cosmetic, cosmetic)
    smart_label = {'unknown': 'неизвестен', 'ok': 'явных признаков риска в прочитанных показателях нет',
                   'warning': 'есть признаки риска', 'critical': 'критические признаки'}.get(smart_risk, smart_risk)
    text = (f'{device.model} — {device.cpu}, {device.ram_gb:g} ГБ RAM\n'
            f'Накопитель: {device.storage_type}, {device.storage_gb:g} ГБ. Графика: {device.gpu}.\n'
            f'Город: {device.city}. Характеристики подтверждены/введены владельцем.\n'
            f'Внешнее состояние (оценка владельца): {condition_label}.\n'
            f'Замечания владельца: {defects.strip() or "Не указаны; требуется осмотр."}\n'
            f'Износ батареи: {str(battery_wear) + "% (по введённым/подтверждённым данным)" if battery_wear is not None else "не определён"}.\n'
            f'SMART: {smart_label}. Полная проверка исправности не проводилась.\n'
            + (ad_note + '\n' if ad_note else '')
            + (f'Ориентир цены: {price["recommended"]:,} ₽.\n' if price else 'Цена пока не определена: недостаточно аналогов.\n')
            + agent_note
            + 'Комплект и условия передачи уточняются. Перед публикацией проверьте все сведения.')
    return {'schema_version': 1, 'created_at': datetime.now(timezone.utc).isoformat(), 'device': asdict(device),
            'diagnostics': diagnostics, 'reference': reference, 'pricing': estimate, 'vision': vision,
            'diagnostic_provenance': evidence_note,
            'confirmed_condition': {'cosmetic': cosmetic, 'battery_wear': battery_wear, 'smart_risk': smart_risk, 'defects': defects},
            'photo_checklist': PHOTO_CHECKLIST, 'advertisement': text,
            'market_provenance': estimate.get('provenance') if estimate.get('market_origin') == 'apish_automatic' else 'Подтверждённые пользователем аналоги после ручного ввода или импорта, в том числе из стороннего поискового API. Прямое получение данных Авито не выполнялось в этом расчёте. Достоверность сведений продавца не гарантируется.'}


def as_json(report):
    return json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False)


def as_markdown(report):
    p = report['pricing']
    lines = ['# Отчёт об оценке ноутбука', report['created_at'], report['market_provenance'],
             '\n## Характеристики', '```json', json.dumps(report['device'], ensure_ascii=False, indent=2), '```',
             '\n## Цена и основания', f'Статус: {p["status"]}', f'Диапазон: {p["range"]}',
             f'Коэффициенты: {p["factors"]}', *['- ' + w for w in p['warnings']],
             '\n## ИИ-оценка', '```json', json.dumps(p.get('agent', {'status': 'not_used'}), ensure_ascii=False, indent=2), '```',
             '\n## Аналоги', '```json', json.dumps({'accepted': p['accepted'], 'rejected': p['rejected']}, ensure_ascii=False, indent=2), '```',
             '\n## Диагностика и эталон', report.get('diagnostic_provenance', ''), '```json', json.dumps({'diagnostics': report['diagnostics'], 'reference': report['reference'], 'vision': report['vision']}, ensure_ascii=False, indent=2), '```',
             '\n## Черновик объявления', report['advertisement'], '\n## Фото', *['- ' + x for x in PHOTO_CHECKLIST]]
    return '\n\n'.join(lines)
