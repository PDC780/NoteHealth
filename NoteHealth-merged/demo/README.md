# Демонстрация оценки по фото в Windows

Локальная Qwen3-VL-2B выдаёт предварительный балл по видимым поверхностям. Для замеченных дефектов интерфейс показывает тип, деталь ноутбука и номер фото. Повторы не добавляют ракурсов. Для клавиатуры модель отдельно проверяет увеличенные фрагменты и полный кадр. Если данных недостаточно, интерфейс просит другой снимок.

## Подготовка свежего клона

Установите 64-разрядный Python 3.12 и выполните эти команды в PowerShell из папки `NoteHealth-merged`.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
New-Item -ItemType Directory -Force .vision-runtime
```

Скачайте файлы ниже. Для первого запуска понадобится интернет и около 1,6 ГБ свободного места для модели и среды исполнения модели, плюс место для зависимостей Python. При медленном соединении подготовьте файлы заранее.

| Файл | Куда поместить |
|---|---|
| [llama.cpp b13035 для Windows x64, CPU](https://github.com/ggml-org/llama.cpp/releases/download/b13035/llama-b13035-bin-win-cpu-x64.zip) | Распакуйте в `.vision-runtime/llama`, чтобы `llama-server.exe` находился непосредственно в этой папке. |
| [Модель Qwen3-VL-2B Q4_K_M](https://huggingface.co/Qwen/Qwen3-VL-2B-Instruct-GGUF/resolve/main/Qwen3VL-2B-Instruct-Q4_K_M.gguf) | Сохраните как `.vision-runtime/model.gguf`. |
| [Визуальный модуль Q8_0](https://huggingface.co/Qwen/Qwen3-VL-2B-Instruct-GGUF/resolve/main/mmproj-Qwen3VL-2B-Instruct-Q8_0.gguf) | Сохраните как `.vision-runtime/vision.gguf`. |

Если NoteHealth уже запущен через `Start.cmd`, закройте его окно запуска, чтобы освободить порт основного приложения. Затем запустите демо из `NoteHealth-merged`.

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\Start-VisionDemo.ps1 -RuntimeDir .\.vision-runtime -Python .\.venv\Scripts\python.exe
```

В браузере откроется вкладка «Внешний осмотр». Выберите [тестовое фото](cracked-screen.png) в поле «Экран» и нажмите «Проанализировать фотографии». На проверке локальная модель вернула «Трещина — экран» и 1 из 5. Для своего ноутбука добавьте фото клавиатуры крупным планом, чтобы модель могла рассмотреть отдельные клавиши. Результат предварительный. Точность на каталоге не измерялась.

## Материалы для проверки и разметки

- [Тестовый снимок](cracked-screen.png) — фото Bahamut0013 из [Wikimedia Commons](https://commons.wikimedia.org/wiki/File:Brokenlaptop.png), общественное достояние.
- [Проверка 484 ссылок из каталога NoteHealth](catalog-photo-review.csv) — результаты проверки доступности на 7 декабря 2026 года и пустые поля для ручной разметки. Разрешения на обучение на этих снимках ещё не подтверждены.
- [163 фотокандидата с Wikimedia Commons](wikimedia-photo-candidates.csv) — ссылки, сведения о лицензиях и результаты проверки доступности. Категории поиска требуют визуальной проверки.
