# Инструкции проекта

- Flask-магазин: сервер в `app.py`, HTML/JS — в `templates/index.html`, данные — в `store_data.json`, загрузки — в `uploads/`. Шаблон большой: ищи нужный участок через `grep` и редактируй точечно, не читай и не перезаписывай целиком.
- Запуск: `python -m pip install flask werkzeug`, затем `python app.py` (http://127.0.0.1:5000). Для защищённых API нужен Firebase ID token.
- Проверки: `python -m unittest -v` запускает оба набора тестов; для узкой проверки — `python -m unittest -v test_store_features` или `python -m unittest -v test_rank_crud`. Тесты подменяют Firebase и используют временный JSON-файл.
- Перед публикацией сохрани копии `store_data.json` и `uploads/`: данные сайта хранятся в JSON, а загрузки локальны.
- `python deploy.py` публикует выбранный в `deploy_config.json` сайт и перезагружает его. Скрипт отправляет бэкенд (`app.py` как удалённый `flask_app.py`, а также как `python.py` в родительскую папку), `store_data.json` и `templates/index.html`; `uploads/` и другие файлы не загружаются. Перед деплоем обязательно выполни `python -m py_compile app.py`; после правок кода запускай деплой, чтобы обновить сайт.
- `deploy_config.json` содержит токен деплоя: не выводи его в ответы и не раскрывай.
