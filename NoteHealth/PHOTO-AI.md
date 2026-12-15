# Локальный фотоанализ NoteHealth

Откройте [внешнее состояние](http://127.0.0.1:8000/) для загрузки снимков. Выберите ракурс для каждого фото. После анализа перейдите к цене в той же вкладке и подтвердите рекомендацию. На [странице оценки](http://127.0.0.1:8000/valuation#exterior) есть ссылка на загрузку снимков. Если модели расходятся, итоговый балл не переносится. Добавьте крупный план спорного участка без бликов.

## Установка на Windows 10/11 x64 из ZIP

1. Используйте сборку ветки `integration/local-photo-ai` на основе main. Если она получена архивом, распакуйте её в отдельную папку, например `C:\NoteHealth-AI`. Внутри нужен файл **Start-NoteHealth-AI.cmd** рядом с README. Старый вложенный архив NoteHealth-Final.zip для этого не используется.
2. Закройте другие запущенные копии NoteHealth, если они занимают порты 8000 и 18767. Дважды щёлкните **Start-NoteHealth-AI.cmd**. Устанавливать Git, Python, Ollama или драйверы NVIDIA отдельно для фотоанализа не требуется.
3. При первом запуске дождитесь установки. Локальная копия [uv 0.13.13](https://github.com/astral-sh/uv/releases/tag/0.13.13) подготовит Python 3.12 и окружение с библиотеками. Скрипт проверит семь файлов по [SHA-256](photo-models.sha256) и скачает недостающие файлы из [закреплённой версии](https://github.com/PDC780/NoteHealth/tree/5b47fbb8915c1498cc97c90468adc02c0c75bc78/NoteHealth/.vision-runtime) на GitHub. Веса и архив llama.cpp занимают около 1,84 ГБ. Дополнительное место нужно для Python, библиотек и временных файлов.
4. После запуска откроется [внешний осмотр](http://127.0.0.1:8000/valuation#exterior). Оставьте консоль открытой. Для остановки нажмите Ctrl+C. При следующем запуске используйте тот же CMD-файл. Проверенные веса используются повторно, фотографии обрабатываются на этом компьютере.

Если связь прервалась, запустите файл повторно. Установщик попробует продолжить загрузку с сохранённого фрагмента. При несовпадении контрольной суммы существующего файла он остановится, чтобы не затереть пользовательские веса. В этом случае распакуйте проект в новую папку. Если для проверки нужен только тест установки, откройте PowerShell рядом с README и выполните

    .\Start-NoteHealth-AI.cmd -Check

Успешная проверка означает, что контрольные суммы совпали, CLIP и обе модели клавиатуры загрузились, а llama-server запускается с параметром версии. Для проверки вывода Qwen запустите сайт и оцените фото.

## Установка из Git

При наличии Git LFS можно получить те же файлы через Git. Для пропуска автоматической загрузки всех весов при клонировании достаточно скачать ZIP по ссылке выше.

    git lfs install
    git clone --single-branch --branch codex/photo-ai-new-ui https://github.com/PDC780/NoteHealth.git
    cd NoteHealth
    git lfs pull
    .\Start-NoteHealth-AI.cmd

Если уже есть подготовленный Python 3.12 x64 с зависимостями из requirements-photo.txt и скачаны все файлы Git LFS, доступен прежний вариант запуска через `NoteHealth\Start-PhotoAI.cmd -Python "C:\путь\к\python.exe"`.

## Какие функции включены

Веб-приложение использует 127.0.0.1:8000, локальный Qwen — 127.0.0.1:18767. Режим фотоанализа включает проверку ракурса, поиск видимых повреждений и проверку клавиатуры. Если нужна передача фото по Wi-Fi, её сервер запускается отдельно. Экспериментальные промежуточные модели из обучения для работы сайта не нужны.

[ИИ-консультант цены](PRICE_AGENT.md) является дополнительной интеграцией. У проекта нет закреплённой модели Ollama для цен. Без неё работает расчёт по формуле. Новый запуск читает локальный файл `NoteHealth/.env`, если он создан для настроек консультанта. Ключи и личные данные в репозиторий не добавляйте.

## Как проверить результат

1. Выберите для фото закрытого ноутбука ракурс «Крышка». Если на снимке видна клавиатура, выберите «Клавиатура».
2. Для проверки отказа загрузите посторонний снимок, например цветок. При отказе балл остаётся пустым, применить рекомендацию нельзя. В серии из нескольких фото исправьте кадр с указанным номером и повторите оценку.
3. Для проверки клавиш снимите клавиатуру в фокусе при хорошем освещении. Сверьте найденные повреждения со снимком до подтверждения.

Результат предварительный. Ошибки и пропуски возможны. Модуль проверки клавиатуры рассматривает наиболее вероятную область на последнем подходящем кадре клавиатуры. Он не определяет название или точное число отсутствующих клавиш. Одно фото не показывает состояние всех поверхностей. Модель не диагностирует внутренние компоненты.

## Что входит в поставку

Веса лежат в [папке .vision-runtime](.vision-runtime/). Их контрольные суммы записаны в [photo-models.sha256](photo-models.sha256). Для обычного запуска повторное обучение не требуется.

| Файлы | Назначение и происхождение |
| --- | --- |
| model.gguf и vision.gguf | [Qwen3-VL-2B-Instruct-GGUF](https://huggingface.co/Qwen/Qwen3-VL-2B-Instruct-GGUF) от Qwen, Q4_K_M и mmproj Q8_0. [Apache 2.0](model-licenses/Apache-2.0.txt) |
| view-clip/vision_model_quantized.onnx и views.npz | [CLIP ViT-B/32 от OpenAI в формате ONNX](https://huggingface.co/Xenova/clip-vit-base-patch32/tree/6b7c523703ae26e39be4b03774966f8571c7f523) и векторы описаний ракурсов из scripts/build_view_vectors.py. [MIT](model-licenses/CLIP.txt) |
| key-v7/detector.pt и verifier.pt | Локальный детектор Faster R-CNN и классификатор на признаках ResNet18. Основа из [Torchvision](https://github.com/pytorch/vision), [BSD-3-Clause](model-licenses/torchvision.txt). Обучение модулей описано в scripts/train_exterior_detector.py и scripts/train_key_verifier.py |
| llama.zip | [llama.cpp b13035, Windows CPU x64](https://github.com/ggml-org/llama.cpp/releases/tag/b13035). [MIT](model-licenses/llama.cpp.txt), лицензия LLVM OpenMP внутри архива |

## Источники обучающих примеров для клавиатуры

Учебный прототип. Для проверки клавиш использованы размеченные фрагменты изображений и их вариации яркости, контраста и масштаба. Исходные фотографии и персональные контрольные снимки не входят в пакет весов. Для повторного использования учитывайте условия источников, включая некоммерческое использование материалов iFixit.

- Wikimedia Commons, [GrammarFascist](https://commons.wikimedia.org/wiki/File:Laptop_keyboard_with_its_keys_removed_for_cleaning.jpg), [Raimond Spekking](https://commons.wikimedia.org/wiki/File:Acer_Extensa_5235_laptop-2891.jpg), [D-Kuru](https://commons.wikimedia.org/w/index.php?curid=112212314), [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/).
- Flickr, [arvindgrover](https://www.flickr.com/photos/60167034@N00/271578559) ([CC BY-SA 2.0](https://creativecommons.org/licenses/by-sa/2.0/)) и [Remko van Dokkum](https://www.flickr.com/photos/24034951@N00/3997730524) ([CC BY 2.0](https://creativecommons.org/licenses/by/2.0/)).
- [NTSB Vehicle Recorder Division, страница 2](https://data.ntsb.gov/Docket/Document/docBLOB?FileExtension=.PDF&ID=40472641#page=2).
- iFixit, [Kaylea](https://www.ifixit.com/Guide/114878), [Steven Park](https://www.ifixit.com/Guide/61812), [Justin Robles](https://www.ifixit.com/Guide/159949), [Philip Le Riche](https://www.ifixit.com/Guide/140548), [Brandon Sky Pimenta](https://www.ifixit.com/Guide/20486), [CC BY-NC-SA 3.0](https://creativecommons.org/licenses/by-nc-sa/3.0/).
