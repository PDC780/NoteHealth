"""Shared API contracts for diagnostics and verified market comparisons."""
from fastapi import APIRouter, HTTPException, UploadFile, File, Query
from pydantic import BaseModel, Field
from fastapi.responses import HTMLResponse
from laptop_eval.diagnostics import collect
from laptop_eval.models import Device, Comparable
from laptop_eval.market import import_csv
from laptop_eval.pricing import estimate
from laptop_eval.report import make_report, as_markdown
from laptop_eval.reference import match_reference
from pathlib import Path
from fastapi.responses import FileResponse
import json
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from laptop_eval.diagnostics import parse_battery_xml
from laptop_eval.health import summarize_smart, assess_inventory
from laptop_eval.evidence import EvidenceStore, compare_evidence
from laptop_eval.catalog_market import catalog_candidates, prepare_comparables
from laptop_eval.price_agent import advise
from laptop_eval.drafts import ValuationDraft
from laptop_eval.print_report import as_html
import sqlite3
from threading import Lock
from time import monotonic

router = APIRouter(tags=['Диагностика и цена'])
ROOT = Path(__file__).resolve().parent
evidence_store = EvidenceStore()
current_lock = Lock()
current_id = None
current_collected = 0.0


class OnlineSearch(BaseModel):
    query: str = Field(min_length=2, max_length=200)
    city: str = Field(min_length=2, max_length=100)


@router.get('/market/online/status')
def online_status():
    from laptop_eval.apish import api_key
    return {'configured': bool(api_key()), 'provider': 'API.SH'}


@router.post('/market/online/search')
def online_search(request: OnlineSearch):
    from laptop_eval.apish import search, SearchError
    try:
        return search(request.query, request.city)
    except SearchError as exc:
        raise HTTPException(400, detail=str(exc)) from None


@router.post('/valuation/draft/validate')
def validate_draft(draft: ValuationDraft):
    return draft.model_dump()


@router.post('/valuation/draft/import')
async def import_draft(file: UploadFile = File(...)):
    try:
        data = await file.read(2_000_001)
        if len(data)>2_000_000:
            raise ValueError('Черновик должен быть не больше 2 МБ')
        return ValuationDraft.model_validate_json(data.decode('utf-8-sig')).model_dump()
    except (ValueError,UnicodeError,RecursionError) as exc:
        raise HTTPException(400,detail='Не удалось открыть черновик: '+str(exc)[:1500]) from exc


@router.get('/start', response_class=HTMLResponse)
def start_page():
    return (ROOT / 'start.html').read_text(encoding='utf-8')


@router.get('/market', response_class=HTMLResponse)
def market_page():
    return (ROOT / 'market.html').read_text(encoding='utf-8')


@router.get('/market/catalog')
def market_catalog(q: str = Query(default='', max_length=200), limit: int = Query(default=20, ge=1, le=50)):
    try:
        return catalog_candidates(ROOT / 'database/laptops.db', q, limit)
    except (sqlite3.Error, OSError) as exc:
        raise HTTPException(503, detail='Каталог недоступен. Используйте ручной ввод или CSV; база не изменена.') from exc


class MarketPreparation(BaseModel):
    comparables: list[dict] = Field(min_length=1, max_length=1000)


@router.post('/market/prepare')
def market_prepare(request: MarketPreparation):
    return prepare_comparables(request.comparables)


@router.get('/valuation', response_class=HTMLResponse)
def valuation_page():
    return (ROOT / 'valuation.html').read_text(encoding='utf-8')


@router.get('/valuation/template')
def valuation_template():
    return FileResponse(ROOT / 'templates/comparables.csv', media_type='text/csv', filename='comparables.csv')


@router.get('/valuation/offers.js')
def offers_script():
    return FileResponse(ROOT / 'valuation_offers.js', media_type='text/javascript')


@router.get('/inventory', response_class=HTMLResponse)
def inventory_page():
    return (ROOT / 'inventory.html').read_text(encoding='utf-8')


class ValuationRequest(BaseModel):
    device: dict
    comparables: list[dict] = Field(default_factory=list, max_length=1000)
    battery_wear: float | None = Field(default=None, ge=0, le=100)
    smart_risk: str = 'unknown'
    cosmetic: str = 'unknown'
    defects: str = Field(default='', max_length=4000)
    photo_score: int | None = Field(default=None, ge=1, le=5, strict=True)
    photo_confirmed: bool = False
    diagnostic_id: str | None = Field(default=None, pattern=r'^[0-9a-f]{32}$')
    diagnostic_override_reason: str = Field(default='', max_length=1000)
    use_price_agent: bool = False
    automatic_market: bool = False
    seller_photos: bool = False
    expand_search: bool = False
    surface_scores: dict[str, int] = Field(default_factory=dict, max_length=6)
    without_photos: bool = False
    market_model: str = Field(default='', max_length=200)
    nationwide: bool = False


@router.post('/hardware/inventory')
def inventory(include_smart: bool = False):
    """Read-only inventory; no benchmarks or file write throughput tests."""
    result = collect(include_smart=include_smart)
    result['origin'] = 'local_system_probe'
    return evidence_store.put(result)


@router.get('/hardware/current')
def current_inventory(refresh: bool = False):
    """Share a read-only local probe across pages for ten minutes. Never reuse imports."""
    global current_id, current_collected
    with current_lock:
        if not refresh and current_id and monotonic() - current_collected < 600:
            try:
                return evidence_store.get(current_id)
            except KeyError:
                pass
        result = inventory(include_smart=True)
        current_id = result['diagnostic_id']
        current_collected = monotonic()
        return result


@router.get('/hardware/evidence/{diagnostic_id}')
def diagnostic_evidence(diagnostic_id: str):
    try:
        return evidence_store.get(diagnostic_id)
    except KeyError as exc:
        raise HTTPException(404, detail='Диагностика больше не доступна. Повторите проверку/импорт или отсоедините её и используйте ручной ввод.') from exc


@router.post('/hardware/import-smart')
async def import_smart(file: UploadFile = File(...)):
    """Analyze an exported smartctl JSON, never execute a user-supplied command."""
    try:
        data = await file.read(2_000_001)
        if len(data) > 2_000_000:
            raise ValueError('JSON должен быть не больше 2 МБ')
        def invalid_constant(value):
            raise ValueError('JSON содержит недопустимое число: ' + value)
        payload = json.loads(data.decode('utf-8-sig'), parse_constant=invalid_constant)
        if not isinstance(payload, dict) or not any(k in payload for k in (
                'smart_status', 'smartctl', 'nvme_smart_health_information_log', 'ata_smart_attributes')):
            raise ValueError('Нужен JSON, экспортированный smartctl -a -j')
        record = summarize_smart(payload)
        record['source'] = 'user_import_smartctl'
        return evidence_store.put({'origin': 'imported_smartctl', 'analyzed_at': datetime.now(timezone.utc).isoformat(),
                'collected_at': None, 'smart': [record], 'batteries': [],
                'assessment': assess_inventory([], [record], record['read_complete']),
                'warnings': ['Импортирован один отчёт диска; принадлежность этому ноутбуку и актуальность не проверены. Другие диски не проверены.']})
    except (ValueError, UnicodeError, RecursionError) as exc:
        raise HTTPException(400, detail=str(exc)) from exc


@router.post('/hardware/import-battery')
async def import_battery(file: UploadFile = File(...)):
    try:
        data = await file.read(2_000_001)
        if len(data) > 2_000_000:
            raise ValueError('XML должен быть не больше 2 МБ')
        batteries = parse_battery_xml(data.decode('utf-8-sig'))
        if not batteries:
            raise ValueError('В отчёте нет элементов Battery. Нужен powercfg /batteryreport /xml')
        return evidence_store.put({'origin': 'imported_batteryreport', 'analyzed_at': datetime.now(timezone.utc).isoformat(),
                'collected_at': None, 'batteries': batteries, 'smart': [],
                'assessment': assess_inventory(batteries, []),
                'warnings': ['Импортированный отчёт батареи: дата измерения и принадлежность ноутбуку не проверены.']})
    except (ValueError, UnicodeError, ET.ParseError) as exc:
        raise HTTPException(400, detail=str(exc)) from exc


@router.post('/valuation/import-csv')
async def upload_comparables(file: UploadFile = File(...)):
    try:
        data = await file.read(2_000_001)
        return {'source': 'user_import', 'comparables': [x.to_dict() for x in import_csv(data)]}
    except (ValueError, UnicodeError) as exc:
        raise HTTPException(400, detail=str(exc)) from exc


@router.post('/valuation/estimate')
def valuation(request: ValuationRequest):
    try:
        result = estimate(Device(**request.device), [Comparable(**x) for x in request.comparables],
                          request.battery_wear, request.smart_risk, request.cosmetic)
        result['provenance'] = 'Аналоги подтверждены пользователем после ручного ввода или импорта. Источник каждой строки указан в source; подтверждение не гарантирует достоверность объявления.'
        return result
    except (TypeError, ValueError) as exc:
        raise HTTPException(400, detail=str(exc)) from exc


@router.post('/valuation/report')
def valuation_report(request: ValuationRequest):
    if request.without_photos:
        request = request.model_copy(update={'cosmetic':'unknown', 'photo_score':None, 'photo_confirmed':False})
    if request.photo_score is not None and not request.photo_confirmed:
        raise HTTPException(400, detail='Подтвердите результат фотоанализа или не используйте его в отчёте.')
    result = valuation(request)
    device = Device(**request.device)
    diagnostics = {}
    if request.diagnostic_id:
        diagnostics = diagnostic_evidence(request.diagnostic_id)
        differences = compare_evidence(diagnostics, device, request.battery_wear, request.smart_risk)
        reason = request.diagnostic_override_reason.strip()
        if differences and not reason:
            raise HTTPException(400, detail='Значения отличаются от диагностики (' +
                                ', '.join(d['field'] for d in differences) +
                                '). Укажите причину ручного изменения или отсоедините диагностику.')
        diagnostics['valuation_comparison'] = differences
        diagnostics['override_reason'] = reason if differences else None
        result['warnings'].extend(diagnostics.get('warnings', []))
        result['warnings'].extend(diagnostics.get('assessment', {}).get('actions', []))
        if differences:
            result['warnings'].append('Цена использует значения владельца, отличающиеся от диагностики. Исходные данные и причина сохранены в отчёте.')
    if request.automatic_market:
        from laptop_eval.automatic_market import automatic_estimate
        from laptop_eval.apish import SearchError
        try:
            result = automatic_estimate(device, request.battery_wear, request.smart_risk,
                                        request.cosmetic, request.market_model, request.nationwide, request.seller_photos,
                                        request.surface_scores if request.photo_confirmed and request.photo_score else {}, request.expand_search)
        except (ValueError, SearchError) as exc:
            raise HTTPException(400, detail=str(exc)) from None
        result['warnings'].extend(diagnostics.get('assessment', {}).get('actions', []))
        if diagnostics.get('valuation_comparison'):
            result['warnings'].append('Цена использует подтверждённые владельцем исправления диагностики; причина сохранена в отчёте.')
    vision = None if request.photo_score is None else {
        'provider': 'local_model_user_confirmed', 'score': request.photo_score,
        'note': 'Балл локальной модели передан и подтверждён пользователем. Категория для цены выбрана отдельно; это не процент износа.'}
    result['agent'] = advise(result, requested=request.use_price_agent)
    if result['agent']['applied']:
        result['formula_recommended'] = result['range']['recommended']
        result['range']['recommended'] = result['agent']['recommended_price']
    if request.use_price_agent:
        result['warnings'].append(result['agent']['message'])
    report = make_report(device, result, diagnostics, match_reference(device, ROOT / 'data/reference_specs.json'),
                         request.cosmetic, request.defects, vision, request.battery_wear, request.smart_risk)
    return {'report': report, 'markdown': as_markdown(report), 'html': as_html(report)}
