from datetime import date
from statistics import median
from .models import norm, number
from .market import canonical_url


COSMETIC = {'unknown': 1.0, 'good': 1.0, 'minor': .95, 'moderate': .85, 'severe': .65}


def condition_factors(battery_wear=None, smart_risk='unknown', cosmetic='unknown'):
    if smart_risk not in ('unknown', 'ok', 'warning', 'critical') or cosmetic not in COSMETIC:
        raise ValueError('Неизвестная категория состояния')
    wear = None if battery_wear is None else number(battery_wear, 'Износ батареи', 0, 100)
    battery = 1 if wear is None else 1 - .15 * wear / 100
    disk = {'unknown': 1, 'ok': 1, 'warning': .9, 'critical': .7}[smart_risk]
    return {'battery': battery, 'storage': disk, 'cosmetic': COSMETIC[cosmetic],
            'technical': round(battery * disk, 4), 'total': round(battery * disk * COSMETIC[cosmetic], 4)}


def estimate(device, comparables, battery_wear=None, smart_risk='unknown', cosmetic='unknown', today=None):
    today = today or date.today()
    factors = condition_factors(battery_wear, smart_risk, cosmetic)
    accepted, rejected, seen = [], [], set()
    for input_index, item in enumerate(comparables):
        reasons = []
        age = (today - date.fromisoformat(item.observed_at)).days
        url = canonical_url(item.url)
        if item.source == 'demo': reasons.append('Демонстрационная строка')
        if not item.verified: reasons.append('Не проверено пользователем')
        if age < 0 or age > 60: reasons.append('Дата вне последних 60 дней')
        if item.condition != 'working_good': reasons.append('База сравнения: исправный, хорошее внешнее состояние')
        for key in ('model', 'cpu', 'gpu', 'city'):
            if norm(getattr(item, key)) != norm(getattr(device, key)):
                reasons.append(f'Не совпадает {key}')
        if item.storage_type != device.storage_type: reasons.append('Другой тип накопителя')
        if not .5 <= item.ram_gb / device.ram_gb <= 2: reasons.append('Слишком отличается RAM')
        if not .5 <= item.storage_gb / device.storage_gb <= 2: reasons.append('Слишком отличается накопитель')
        if url in seen: reasons.append('Повтор ссылки')
        if reasons:
            rejected.append({'input_index': input_index, 'url': item.url, 'reasons': reasons})
            continue
        seen.add(url)
        # Deliberately modest, disclosed coursework heuristics, not a trained model.
        adjustment = max(.85, min(1.15, 1 + .04 * (device.ram_gb / item.ram_gb - 1)
                                 + .06 * (device.storage_gb / item.storage_gb - 1)))
        accepted.append({**item.to_dict(), 'input_index': input_index, 'configuration_factor': round(adjustment, 4),
                         'adjusted_price': round(item.price * adjustment, 2)})
    warnings = ['Цены предложений, не завершённых сделок. Коэффициенты учебные, не обучены на рынке.']
    if battery_wear is None: warnings.append('Износ батареи неизвестен; нейтральный множитель не подтверждает исправность.')
    if smart_risk == 'unknown': warnings.append('SMART неизвестен; состояние диска не подтверждено.')
    if cosmetic == 'unknown': warnings.append('Внешнее состояние не подтверждено.')
    result = {'status': 'insufficient_data', 'accepted': accepted, 'rejected': rejected,
              'factors': factors, 'warnings': warnings, 'currency': 'RUB', 'range': None}
    if not accepted:
        warnings.append('Нет подходящих реальных аналогов: цена не рассчитана.')
        return result
    values = [x['adjusted_price'] for x in accepted]
    center = median(values)
    mad = median(abs(x - center) for x in values)
    # Keep all accepted evidence visible; median resists single extreme prices.
    uncertainty = max(.1 if len(values) >= 5 else .2, min(.5, 1.4826 * mad / center))
    if None is battery_wear or smart_risk == 'unknown' or cosmetic == 'unknown':
        uncertainty = min(.6, uncertainty + .05)
    adjusted = center * factors['total']
    result.update(status='estimate', baseline=round(center), sample_size=len(values),
                  confidence='низкая' if len(values) < 5 else 'умеренная', uncertainty=uncertainty,
                  range={'low': round(adjusted * (1 - uncertainty)), 'recommended': round(adjusted),
                         'high': round(adjusted * (1 + uncertainty))})
    if len(values) < 5: warnings.append('Менее пяти аналогов: предварительная оценка с расширенной вилкой.')
    if max(values) > center * 2 or min(values) < center * .5:
        warnings.append('Большой разброс: перепроверьте комплектацию и подозрительные цены.')
    return result
