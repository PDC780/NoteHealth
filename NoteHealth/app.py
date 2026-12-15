"""Local photo-based cosmetic condition baseline. Run `python app.py train` first."""
import csv
import io
import json
import os
import sys
from pathlib import Path

import joblib
import numpy as np
from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import HTMLResponse
from starlette.concurrency import run_in_threadpool
from PIL import Image, ImageFilter, ImageOps, UnidentifiedImageError
from sklearn.linear_model import Ridge
from sklearn.metrics.pairwise import cosine_similarity

ROOT = Path(__file__).parent
DATA = ROOT / "data"
MODEL = DATA / "model.joblib"
VIEWS = {"lid", "keyboard", "screen", "ports", "bottom", "damage", "other"}
REQUIRED = {"lid", "keyboard", "screen", "ports", "bottom"}
MAX_BYTES = 12 * 1024 * 1024
app = FastAPI(title="Оценка внешнего состояния ноутбука")


def features(image):
    image = ImageOps.exif_transpose(image).convert("RGB")
    image.thumbnail((1024, 1024))
    if min(image.size) < 160:
        raise ValueError("Фото слишком маленькое: минимум 160 пикселей по короткой стороне")
    gray = ImageOps.grayscale(image)
    sharpness = float(np.asarray(gray.filter(ImageFilter.FIND_EDGES), dtype=np.float32).var())
    small = np.asarray(image.resize((24, 24)), dtype=np.float32) / 255.0
    g = np.asarray(gray.resize((64, 64)), dtype=np.float32) / 255.0
    dx = np.diff(g, axis=1)[:-1, :]
    dy = np.diff(g, axis=0)[:, :-1]
    angles = np.arctan2(dy, dx)
    magnitude = np.hypot(dx, dy)
    hist = np.histogram(angles, bins=16, range=(-np.pi, np.pi), weights=magnitude)[0]
    hist = hist / (np.linalg.norm(hist) + 1e-8)
    color = np.histogram(small, bins=16, range=(0, 1))[0].astype(np.float32)
    color /= np.linalg.norm(color) + 1e-8
    vector = np.concatenate([small.reshape(-1), hist, color]).astype(np.float32)
    vector /= np.linalg.norm(vector) + 1e-8
    return vector, sharpness


def parse_defects(value):
    return [x.strip() for x in value.split(";") if x.strip()]


def load_rows():
    path = DATA / "labels.csv"
    if not path.exists():
        raise ValueError("Создайте data/labels.csv по образцу data/labels.example.csv")
    with path.open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    if not rows:
        raise ValueError("Таблица разметки пуста")
    records = []
    scores = {}
    for i, row in enumerate(rows, 2):
        try:
            laptop = row["laptop_id"].strip()
            relative = Path(row["path"])
            view = row["view"].strip()
            score = int(row["score"])
            if not laptop or relative.is_absolute() or ".." in relative.parts or view not in VIEWS or score not in range(1, 6):
                raise ValueError("некорректный id, путь, ракурс или оценка")
            photo = (DATA / relative).resolve()
            if not photo.is_relative_to(DATA.resolve()):
                raise ValueError("фото должно быть внутри data")
            with Image.open(photo) as image:
                vector, sharpness = features(image)
            if laptop in scores and scores[laptop] != score:
                raise ValueError("у одного ноутбука разные итоговые оценки")
            scores[laptop] = score
            records.append({"laptop_id": laptop, "path": str(relative), "view": view,
                            "score": score, "defects": parse_defects(row.get("defects", "")),
                            "vector": vector, "sharpness": sharpness})
        except (KeyError, OSError, UnidentifiedImageError, ValueError) as exc:
            raise ValueError(f"Ошибка в строке {i}: {exc}") from exc
    return records


def train():
    rows = load_rows()
    laptops = {r["laptop_id"] for r in rows}
    if len(laptops) < 6 or len({r["score"] for r in rows}) < 2:
        raise ValueError("Для обучения нужно минимум 6 разных ноутбуков и 2 класса оценки")
    x = np.stack([r["vector"] for r in rows])
    y = np.array([r["score"] for r in rows])
    # Each laptop contributes equal total weight regardless of photo count.
    counts = {l: sum(r["laptop_id"] == l for r in rows) for l in laptops}
    weights = np.array([1 / counts[r["laptop_id"]] for r in rows])
    reg = Ridge(alpha=1.0).fit(x, y, sample_weight=weights)
    bundle = {"rows": rows, "reg": reg, "vectors": x, "laptops": len(laptops)}
    joblib.dump(bundle, MODEL)
    return {"photos": len(rows), "laptops": len(laptops), "classes": sorted(set(y.tolist()))}


def predict(photos, views):
    if not MODEL.exists():
        raise ValueError("Модель ещё не обучена. Добавьте размеченные фото и запустите python app.py train")
    bundle = joblib.load(MODEL)
    if not photos or len(photos) != len(views) or len(photos) > 12:
        raise ValueError("Передайте от 1 до 12 фотографий и по одному ракурсу для каждой")
    if any(v not in VIEWS for v in views):
        raise ValueError("Неизвестный ракурс")
    queries = []
    quality_warnings = []
    for i, photo in enumerate(photos):
        with Image.open(io.BytesIO(photo)) as image:
            vector, sharpness = features(image)
        if sharpness < 80:
            quality_warnings.append(f"Фото {i + 1} может быть размытым или малоконтрастным")
        queries.append(vector)
    q = np.stack(queries)
    similarities = cosine_similarity(q, bundle["vectors"])
    candidates = []
    for j, row in enumerate(bundle["rows"]):
        same_view = [i for i, v in enumerate(views) if v == row["view"]]
        if not same_view:
            continue
        sim = max(float(similarities[i, j]) for i in same_view)
        candidates.append({"laptop_id": row["laptop_id"], "path": row["path"],
                           "view": row["view"], "score": row["score"],
                           "similarity": round(sim, 3), "defects": row["defects"]})
    best = {}
    for item in sorted(candidates, key=lambda x: -x["similarity"]):
        best.setdefault(item["laptop_id"], item)
    similar = list(best.values())[:5]
    raw = bundle["reg"].predict(q)
    score = int(np.clip(np.rint(np.median(raw)), 1, 5))
    missing = sorted(REQUIRED - set(views))
    warnings = quality_warnings + (["Не хватает ракурсов: " + ", ".join(missing)] if missing else [])
    if not similar:
        warnings.append("В базе нет фотографий с такими ракурсами; похожие примеры не найдены")
    # This baseline has no calibrated probabilities or trained defect detector.
    return {"score": score, "scale": "1–5, только внешнее состояние",
            "confidence": "не калибрована", "status": "предварительная оценка",
            "visible_defects": [], "defect_note": "Автоматическое распознавание дефектов не обучено; показана разметка похожих примеров, а не дефекты загруженного ноутбука.",
            "similar_examples": similar, "warnings": warnings,
            "note": "По фото нельзя оценить аккумулятор, производительность и внутреннюю исправность."}


@app.get("/", response_class=HTMLResponse)
def home():
    return """<!doctype html><html lang='ru'><meta charset='utf-8'><title>Состояние ноутбука</title>
<style>body{font:16px system-ui;max-width:760px;margin:40px auto;padding:0 16px;line-height:1.5}label{display:block;margin:12px 0}button{padding:10px 18px}pre{white-space:pre-wrap;background:#f2f2f2;padding:16px}button{font:inherit;font-weight:500;cursor:pointer;background:#edf0f3;color:#354454;border:1px solid #cdd5dc;border-radius:9px;padding:10px 16px;margin:6px 6px 6px 0;transition:background .15s}
button:hover:not(:disabled){background:#dde4ea}
button.primary{background:#287454;border-color:#287454;color:white;font-weight:600}
button.primary:hover:not(:disabled){background:#205f45}
button:focus-visible{outline:3px solid #75bba2;outline-offset:3px}
button:disabled{opacity:.55;cursor:default}
</style>
<nav><a href="/start">Главная</a> · <a href="/inventory">Внутреннее состояние</a> · <a href="/">Внешнее состояние</a> · <a href="/valuation">Цена и объявление</a></nav><h1>Оценка внешнего состояния ноутбука</h1><p>Загрузите фотографии и выберите ракурс каждого снимка. Если на общем фото хотите проверить клавиши, выберите «Клавиатура».</p>
<div id="rows"></div><button id="add-photo" type="button">Добавить фото</button>
<button id="evaluate" class="primary" type="button">Проанализировать фотографии</button><button id="toPrice" class="primary" hidden>Перейти к оценке цены</button><pre id="result" role="status"></pre>
<script>
const rows = document.getElementById('rows');
const addButton = document.getElementById('add-photo');
const evaluateButton = document.getElementById('evaluate');
const result = document.getElementById('result');
let photoRevision=0;
rows.addEventListener('change',()=>{
    photoRevision++;
    sessionStorage.removeItem('nhPhoto');
    document.getElementById('toPrice').hidden=true;
    result.textContent='';
});
function add() {
    const row = document.createElement('label');
    row.innerHTML = 'Вставить фото <input type="file" accept="image/jpeg,image/png,image/webp"> '
        + '<select aria-label="Ракурс"><option value="" selected disabled>Выберите ракурс</option>'
        + '<option value="lid">Крышка</option>'
        + '<option value="keyboard">Клавиатура</option><option value="screen">Экран</option>'
        + '<option value="ports">Порты</option><option value="bottom">Низ</option>'
        + '<option value="damage">Повреждение</option><option value="other">Другое</option></select>';
    rows.append(row);
    addButton.disabled = rows.children.length >= 6;
}
addButton.onclick = add;
add();
evaluateButton.onclick = async () => {
    const form = new FormData();
    for (const row of rows.children) {
        const file = row.querySelector('input').files[0];
        if (!file) continue;
        const view = row.querySelector('select');
        if (!view.value) {
            result.textContent = 'Выберите ракурс для каждого загруженного фото.';
            view.focus();
            return;
        }
        form.append('photos', file);
        form.append('views', view.value);
    }
    if (!form.has('photos')) {
        result.textContent = 'Добавьте хотя бы одну фотографию.';
        return;
    }
    const revision=photoRevision;
    evaluateButton.disabled = true;
    document.getElementById('toPrice').hidden=true;
    sessionStorage.removeItem('nhPhoto');
    result.textContent = 'Анализируем фотографии на этом компьютере. Проверка нескольких ракурсов может занять несколько минут…';
    try {
        const response = await fetch('/predict', {method: 'POST', body: form});
        const data = await response.json();
        if(revision!==photoRevision)return;
        if (!response.ok) throw new Error(typeof data.detail === 'string' ? data.detail : 'Проверьте выбранные файлы.');
        if(Number.isInteger(data.score)&&data.score>=1&&data.score<=5){
            const entry={score:data.score,surface_scores:data.surface_scores||{},note:data.note,warnings:data.warnings,visible_defects:data.visible_defects||[],at:Date.now(),confirmed:false};
            sessionStorage.setItem('nhPhoto',JSON.stringify(entry));
            const transfer=document.getElementById('toPrice');transfer.hidden=false;
            transfer.onclick=()=>{location.href='/valuation#exterior'};
        }
        result.textContent = [
            data.scope==='visible_surfaces_only' ? 'Проверенные поверхности — '+data.score+' из 5. Это не оценка всего ноутбука.' : data.surface_score ? 'Частичная оценка внешнего вида' : data.score == null ? 'Нужны дополнительные снимки. Общий балл не выставлен.' : 'Предварительная оценка — ' + data.score + ' из 5.',
            ...(data.warnings || []), data.defect_note,
            ...(data.visible_defects || []).map(d => '• ' + d.kind + ' — ' + d.part + ' (фото ' + d.photo + ')'),
            data.model ? 'ИИ-модель: ' + data.model : '', data.note
        ].filter(Boolean).join(String.fromCharCode(10));
    } catch (error) {
        result.textContent = 'Анализ недоступен. ' + error.message;
    } finally {
        evaluateButton.disabled = false;
    }
};
</script></html>"""


@app.post("/predict")
async def api_predict(photos: list[UploadFile] = File(...), views: list[str] = File(...)):
    try:
        use_vision = os.environ.get("NOTEHEALTH_VISION") == "1"
        if use_vision and not 1 <= len(photos) == len(views) <= 6:
            raise ValueError("Передайте от 1 до 6 фотографий с ракурсами")
        limit = 10_000_000 if use_vision else MAX_BYTES
        content = []
        for photo in photos:
            if photo.content_type not in {"image/jpeg", "image/png", "image/webp"}:
                raise ValueError("Поддерживаются только JPEG, PNG и WebP")
            data = await photo.read(limit + 1)
            if len(data) > limit:
                raise ValueError('Размер одного файла не должен превышать ' + ('10 МБ' if use_vision else '12 МБ'))
            content.append(data)
        if use_vision:
            from photo_vision import assess
            return await run_in_threadpool(assess, content, views)
        return await run_in_threadpool(predict, content, views)
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except (ValueError, UnidentifiedImageError, OSError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


if __name__ == "__main__":
    if len(sys.argv) == 2 and sys.argv[1] == "train":
        try:
            print(json.dumps(train(), ensure_ascii=False))
        except ValueError as exc:
            print(str(exc), file=sys.stderr)
            sys.exit(1)
    else:
        print("Использование: python app.py train; uvicorn app:app --reload")


@app.get("/hardware", response_class=HTMLResponse)
def hardware_page():
    return """<!doctype html><html lang='ru'><meta charset='utf-8'><title>Диагностика ноутбука</title>
<style>body{font:16px system-ui;max-width:900px;margin:32px auto;padding:0 16px;line-height:1.5}button{padding:10px 18px;font:inherit}table{border-collapse:collapse;width:100%;margin-top:20px}td,th{border-bottom:1px solid #ddd;padding:8px;text-align:left}small{color:#555}pre{white-space:pre-wrap;background:#f4f4f4;padding:12px}button{font:inherit;font-weight:500;cursor:pointer;background:#edf0f3;color:#354454;border:1px solid #cdd5dc;border-radius:9px;padding:10px 16px;margin:6px 6px 6px 0;transition:background .15s}
button:hover:not(:disabled){background:#dde4ea}
button.primary{background:#287454;border-color:#287454;color:white;font-weight:600}
button.primary:hover:not(:disabled){background:#205f45}
button:focus-visible{outline:3px solid #75bba2;outline-offset:3px}
button:disabled{opacity:.55;cursor:default}
</style>
<p><a href="/inventory" target="_top">← Внутреннее состояние</a></p><h1>Короткие тесты</h1><p>Локальные короткие тесты CPU, памяти и накопителя. Проверка занимает около 10 секунд и временно нагружает ноутбук. Измерения выполняются на компьютере, где запущен сервер.</p>
<button id='start' class="primary">Начать проверку</button> <button id='save' hidden>Скачать JSON</button><p id='state'></p><div id='result'></div>
<script>
let report;const state=document.getElementById('state'),out=document.getElementById('result');
document.getElementById('start').onclick=async()=>{state.textContent='Проверка идёт…';out.textContent='';try{let r=await fetch('/hardware/run',{method:'POST'});report=await r.json();if(!r.ok)throw Error(report.detail||'Ошибка');state.textContent='Проверка завершена';render(report);document.getElementById('save').hidden=false}catch(e){state.textContent='Ошибка: '+e.message}};
document.getElementById('save').onclick=()=>{let a=document.createElement('a');a.href=URL.createObjectURL(new Blob([JSON.stringify(report,null,2)],{type:'application/json'}));a.download='notehealth-hardware.json';a.click();URL.revokeObjectURL(a.href)};
function render(r){let h=document.createElement('h2');h.textContent=r.scores.overall===null?'Итоговая оценка пока недоступна':'Оценка состояния: '+r.scores.overall+'/100';out.append(h);let p=document.createElement('p');p.textContent=r.scores.explanation+' Измерено '+r.scores.coverage.measured+' из '+r.scores.coverage.total+' показателей.';out.append(p);let table=document.createElement('table');table.innerHTML='<tr><th>Проверка</th><th>Результат</th><th>Примечание</th></tr>';for(let c of Object.values(r.checks)){let tr=table.insertRow();for(let value of [c.name,c.status==='measured'?String(c.value)+' '+(c.unit||''):c.status==='error_detected'?'Обнаружено несовпадение данных':'Не проверено',c.detail||'']){let td=tr.insertCell();td.textContent=value}}out.append(table);for(let w of r.warnings){let p=document.createElement('p');p.textContent='⚠ '+w;out.append(p)}}
</script></html>"""


@app.post("/hardware/run")
def api_hardware_run():
    from hardware import run
    return run()


# Keep the team's local photo model and Wi-Fi workflow; add shared services.
from integration import router as integration_router
app.include_router(integration_router)
