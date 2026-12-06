"""Shared API contracts for diagnostics and verified market comparisons."""
from fastapi import APIRouter, HTTPException, UploadFile, File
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

router = APIRouter(tags=['Диагностика и цена'])
ROOT = Path(__file__).resolve().parent


@router.get('/valuation', response_class=HTMLResponse)
def valuation_page():
    return (ROOT / 'valuation.html').read_text(encoding='utf-8')


@router.get('/valuation/template')
def valuation_template():
    return FileResponse(ROOT / 'templates/comparables.csv', media_type='text/csv', filename='comparables.csv')


@router.get('/inventory', response_class=HTMLResponse)
def inventory_page():
    return """<!doctype html><html lang="ru"><meta charset="utf-8">
<title>Инвентаризация NoteHealth</title>
<style>body{font:16px system-ui;max-width:900px;margin:40px auto;padding:16px}pre{white-space:pre-wrap}button{padding:12px}</style>
<a href="/">Фотографии</a> · <a href="/hardware">Нагрузочные тесты</a> · <a href="/valuation">Оценка цены</a> · <a href="/docs">API</a>
<h1>Характеристики, батарея и SMART</h1>
<p>Проверяется компьютер, на котором запущена программа. Нагрузочные тесты не выполняются.</p>
<label><input id="smart" type="checkbox">Читать SMART через установленный smartctl</label>
<p><button id="run">Собрать сведения</button> <button id="save" hidden>Скачать JSON</button></p><pre id="result"></pre>
<script>let report;const b=document.getElementById('run'),o=document.getElementById('result'),save=document.getElementById('save');
b.onclick=async()=>{b.disabled=true;save.hidden=true;o.textContent='Сбор данных…';try{let r=await fetch('/hardware/inventory?include_smart='+document.getElementById('smart').checked,{method:'POST'});let d=await r.json();if(!r.ok)throw Error(d.detail||'Ошибка');report=d;o.textContent=JSON.stringify(d,null,2);save.hidden=false}catch(e){o.textContent=e.message}finally{b.disabled=false}};
save.onclick=()=>{let u=URL.createObjectURL(new Blob([JSON.stringify(report,null,2)],{type:'application/json'}));let a=document.createElement('a');a.href=u;a.download='notehealth-inventory.json';a.click();setTimeout(()=>URL.revokeObjectURL(u),1000)};</script></html>"""


class ValuationRequest(BaseModel):
    device: dict
    comparables: list[dict] = Field(default_factory=list, max_length=1000)
    battery_wear: float | None = Field(default=None, ge=0, le=100)
    smart_risk: str = 'unknown'
    cosmetic: str = 'unknown'
    defects: str = Field(default='', max_length=4000)
    photo_score: int | None = Field(default=None, ge=1, le=5, strict=True)
    photo_confirmed: bool = False


@router.post('/hardware/inventory')
def inventory(include_smart: bool = False):
    """Read-only inventory; no benchmarks or file write throughput tests."""
    return collect(include_smart=include_smart)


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
        result['provenance'] = 'Аналоги введены пользователем. Автоматическое получение цен Авито не выполнялось.'
        return result
    except (TypeError, ValueError) as exc:
        raise HTTPException(400, detail=str(exc)) from exc


@router.post('/valuation/report')
def valuation_report(request: ValuationRequest):
    if request.photo_score is not None and not request.photo_confirmed:
        raise HTTPException(400, detail='Подтвердите результат фотоанализа или не используйте его в отчёте.')
    result = valuation(request)
    device = Device(**request.device)
    vision = None if request.photo_score is None else {
        'provider': 'local_model_user_confirmed', 'score': request.photo_score,
        'note': 'Балл локальной модели передан и подтверждён пользователем. Категория для цены выбрана отдельно; это не процент износа.'}
    report = make_report(device, result, {}, match_reference(device, ROOT / 'data/reference_specs.json'),
                         request.cosmetic, request.defects, vision, request.battery_wear, request.smart_risk)
    return {'report': report, 'markdown': as_markdown(report)}
