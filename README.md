# ИС «Управление заявками на экскурсии» (версия v2.0)

Веб-приложение на Python (Flask) и MySQL с ролевой моделью доступа (RBAC), журналом аудита, модулем управления статусами и историей переходов заявок и REST API (15 маршрутов).

## Быстрый запуск

1. Создайте и активируйте виртуальное окружение:
   ```bash
   python -m venv .venv
   .venv\Scripts\activate
   ```
2. Установите зависимости:
   ```bash
   pip install -r requirements.txt
   ```
3. Создайте файл `.env` на основе `.env.example` и укажите параметры подключения к MySQL (по умолчанию порт Open Server `3307`).
4. Разверните базу данных одним из способов:
   - импортируйте `database/excursion_bureau_v2.sql` в phpMyAdmin (чистая установка v2.0);
   - или выполните `database/migration_v1_to_v2.sql` поверх БД v1.0;
   - или сразу запустите `python app.py` — функция `init_db()` создаст и наполнит таблицы автоматически.
5. Запустите приложение:
   ```bash
   python app.py
   ```
   Сайт будет доступен по адресу `http://127.0.0.1:5000`.

## Проверка тестами и линтером

```bash
pytest -v
flake8 app.py test_app.py
```

## Коллекция Postman

Импортируйте `postman/Excursion_Bureau_REST_API.postman_collection.json` в Postman и задайте в переменных коллекции `admin_api_key` и `manager_api_key` значения из `.env` (по умолчанию `admin-secret-key-2026` и `manager-secret-key-2026`).
