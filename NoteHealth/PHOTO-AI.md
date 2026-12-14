# Локальный фотоанализ NoteHealth

## Первый запуск на Windows x64

Нужны Git с Git LFS и Python 3.12 x64 с pip. Закройте ранее запущенный NoteHealth, если он занимает порт 8000. Откройте PowerShell в папке, куда хотите скачать проект.

    git lfs install
    git clone --single-branch --branch codex/photo-ai-new-ui https://github.com/PDC780/NoteHealth.git
    cd NoteHealth
    git lfs pull
    .\NoteHealth\Start-PhotoAI.cmd

Если эта ветка уже скачана, обновите её через Git, выполните `git lfs pull` и запустите `NoteHealth\Start-PhotoAI.cmd`. Веса и архив llama.cpp занимают около 1,84 ГБ. При первом запуске нужны интернет для установки библиотек и дополнительное место для окружения Python. Скрипт проверяет SHA-256 файлов, распаковывает сервер и готовит отдельное окружение в папке .venv-photo.

После запуска откройте [внешний осмотр](http://127.0.0.1:8000/valuation#exterior). Оставьте консоль открытой. Для остановки нажмите Ctrl+C. Этот запуск включает веб-приложение на 127.0.0.1:8000 и локальную модель на 127.0.0.1:18767. Сервер передачи фото по Wi-Fi запускается отдельно. Обработка фотографий происходит локально.

Для проверки установки без запуска сайта выполните из корня репозитория

    .\NoteHealth\Start-PhotoAI.cmd -Check

Чтобы использовать собственное окружение с установленными зависимостями из requirements-photo.txt, укажите путь к его интерпретатору через параметр `-Python`. При ошибке проверки весов выполните `git lfs pull` в клоне репозитория. Если вместо весов скачались текстовые указатели, проверьте наличие Git LFS.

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
