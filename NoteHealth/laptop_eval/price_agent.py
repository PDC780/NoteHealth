"""Optional Ollama advice constrained to the deterministic estimate and its evidence."""
import json
import os
from urllib.parse import urlsplit
from typing import Literal
import requests
from pydantic import BaseModel, ConfigDict, Field


class Advice(BaseModel):
    model_config = ConfigDict(extra='forbid')
    decision: Literal['recommend', 'abstain']
    recommended_price: int | None = Field(ge=1, strict=True)
    evidence_ids: list[str] = Field(max_length=30)
    reason_codes: list[str] = Field(max_length=5)


def configuration():
    model = os.getenv('NOTEHEALTH_PRICE_MODEL', '').strip()
    url = os.getenv('NOTEHEALTH_OLLAMA_URL', 'http://127.0.0.1:11434').rstrip('/')
    try:
        parts = urlsplit(url)
        valid = (parts.scheme == 'http' and parts.hostname == '127.0.0.1' and
                 parts.port is not None and 1 <= parts.port <= 65535 and
                 not parts.username and not parts.password and not parts.path and not parts.query and not parts.fragment)
    except ValueError:
        valid = False
    if not valid or len(model) > 200 or ':cloud' in model.lower():
        raise ValueError('Укажите локальную модель и HTTP-адрес 127.0.0.1 с портом')
    return model, url


def allowed_reasons(pricing):
    reasons = {}
    if len(pricing['accepted']) < 5:
        reasons['small_sample'] = 'Менее пяти аналогов: оценка предварительная.'
    prices = [a['adjusted_price'] for a in pricing['accepted']]
    if prices and max(prices) != min(prices):
        reasons['price_spread'] = 'Нормализованные цены аналогов различаются; сохранён диапазон расчёта.'
    elif prices:
        reasons['equal_prices'] = 'Нормализованные цены предоставленных аналогов совпадают.'
    if pricing['factors']['total'] < 1:
        reasons['condition_discount'] = 'В расчёте уже учтена понижающая поправка состояния; повторно её применять нельзя.'
    reasons['asking_prices'] = 'Использованы цены предложений, а не завершённых сделок.'
    return reasons


def advise(pricing, requested=False):
    """Return advice only. The caller retains the formula result on every failure."""
    def fallback(status, message):
        return {'status': status, 'applied': False, 'message': message}
    if not requested:
        return fallback('not_requested', 'ИИ не запрошен; использована формула.')
    if not pricing['range'] or len(pricing['accepted']) < 3:
        return fallback('insufficient_data', 'Для ИИ нужны хотя бы три подходящих проверенных аналога. Использована формула.')
    if len(pricing['accepted']) > 30:
        return fallback('too_many_comparables', 'Более 30 аналогов: использована формула по всей выборке, без скрытого усечения данных.')
    try:
        model, url = configuration()
    except ValueError as exc:
        return fallback('not_configured', str(exc) + '. Использована формула.')
    if not model:
        return fallback('not_configured', 'NOTEHEALTH_PRICE_MODEL не задана. Использована формула.')
    reasons = allowed_reasons(pricing)
    evidence = [{'id':f'A{i+1}', 'price':a['price'], 'adjusted_price':a['adjusted_price'],
                 'ram_gb':a['ram_gb'], 'storage_gb':a['storage_gb'], 'observed_at':a['observed_at']}
                for i,a in enumerate(pricing['accepted'])]
    schema = Advice.model_json_schema()
    schema['properties']['evidence_ids']['items']['enum'] = [e['id'] for e in evidence]
    schema['properties']['reason_codes']['items']['enum'] = list(reasons)
    inputs = {'range':pricing['range'], 'factors':pricing['factors'], 'evidence':evidence,
              'allowed_reasons':reasons}
    request = {'model':model, 'stream':False, 'format':schema, 'keep_alive':'2m',
               'options':{'temperature':0, 'num_predict':512, 'num_ctx':8192},
               'messages':[
                   {'role':'system','content':'Ты консультант цены ноутбука. Используй только предоставленные числовые данные. '
                    'Нет доступа к рынку, сайтам или новым фактам. Выбери целую цену внутри range.low..range.high. '
                    'Поправки состояния уже учтены. Укажи минимум три разных evidence_ids и хотя бы один допустимый reason_code. '
                    'Если обосновать цену нельзя, верни decision=abstain и recommended_price=null. Верни JSON по схеме: '+json.dumps(schema)},
                   {'role':'user','content':json.dumps(inputs,ensure_ascii=False)}]}
    try:
        with requests.Session() as session:
            session.trust_env = False  # Local requests must not pass through an external proxy.
            with session.post(url+'/api/chat',json=request,timeout=(3,45),allow_redirects=False,stream=True) as response:
                if response.status_code != 200:
                    return fallback('unavailable','Локальная модель не ответила успешно. Использована формула.')
                chunks, size = [], 0
                for chunk in response.iter_content(8192):
                    size += len(chunk)
                    if size > 65536:
                        raise ValueError('Слишком большой ответ')
                    chunks.append(chunk)
                envelope = json.loads(b''.join(chunks))
        if not isinstance(envelope,dict) or envelope.get('done') is not True or envelope.get('done_reason') == 'length':
            raise ValueError('Неполный ответ')
        advice = Advice.model_validate_json(envelope['message']['content'])
        if advice.decision == 'abstain':
            return fallback('abstained','Модель воздержалась от рекомендации. Использована формула.')
        ids = set(advice.evidence_ids)
        if (advice.recommended_price is None or
            not pricing['range']['low'] <= advice.recommended_price <= pricing['range']['high'] or
            len(ids) < 3 or len(ids) != len(advice.evidence_ids) or
            not ids.issubset({e['id'] for e in evidence}) or
            not advice.reason_codes or not set(advice.reason_codes).issubset(reasons)):
            raise ValueError('Рекомендация вне ограничений')
        refs = [{'id':f'A{i+1}','url':a['url']} for i,a in enumerate(pricing['accepted']) if f'A{i+1}' in ids]
        return {'status':'complete','applied':True,'provider':'ollama_loopback','model':model,
                'recommended_price':advice.recommended_price,'evidence':refs,
                'reason_codes':list(dict.fromkeys(advice.reason_codes)),
                'explanations':[reasons[c] for c in dict.fromkeys(advice.reason_codes)],
                'message':'ИИ выбрал ориентир внутри диапазона формулы. Это рекомендация, не проверка рынка и не гарантия цены продажи.'}
    except requests.RequestException:
        return fallback('unavailable','Локальный сервер недоступен или истекло время ожидания. Использована формула.')
    except (ValueError, KeyError, TypeError, RecursionError):
        return fallback('invalid_response','Ответ ИИ не прошёл проверку формата, цены или источников. Использована формула.')
