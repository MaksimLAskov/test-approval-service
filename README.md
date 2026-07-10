# approval-service

Backend-сервис согласования контента на FastAPI.

## Что реализовано

- создание, чтение и список заявок;
- approve / reject / cancel;
- изоляция данных по workspace;
- проверка permissions;
- идемпотентность всех изменяющих запросов через `Idempotency-Key`;
- запрет перехода из одного финального состояния в другое;
- аудит каждого успешного изменения;
- transactional outbox для будущей интеграции через события;
- SQLite для быстрого локального старта и PostgreSQL в Docker Compose;
- Alembic migrations и pytest (11 сценариев).

## Быстрый запуск через Docker

```bash
docker compose up --build
```

API: `http://localhost:8000`  
Swagger: `http://localhost:8000/docs`

## Локальный запуск без Docker

Требуется Python 3.12+.

```bash
python -m venv .venv
# Windows:
.venv\Scripts\activate
# Linux/macOS:
source .venv/bin/activate

pip install -e ".[test]"
cp .env.example .env
alembic upgrade head
uvicorn app.main:app --reload
```

## Тесты

```bash
pytest
```

## Auth-заглушка

Каждый защищённый запрос содержит:

- `X-Workspace-Id`: workspace пользователя;
- `X-User-Id`: внешний идентификатор пользователя;
- `X-Actions`: действия через запятую.

Пример:

```text
X-Workspace-Id: ws_1
X-User-Id: usr_42
X-Actions: approval:read,approval:create,approval:decide,approval:cancel
```

Workspace в заголовке обязан совпадать с `{workspace_id}` в URL.

## Идемпотентность

Для `POST` обязателен заголовок:

```text
Idempotency-Key: 8f0e36d4-5cb1-4fb0-b4ac-55e24d2e79b4
```

Ключ scoped по workspace и операции. Повтор с тем же payload возвращает сохранённый ответ. Повтор ключа с другим payload возвращает `409 idempotency_conflict`.

## Пример создания

```bash
curl -X POST http://localhost:8000/api/v1/workspaces/ws_1/approval-requests \
  -H "Content-Type: application/json" \
  -H "X-Workspace-Id: ws_1" \
  -H "X-User-Id: usr_42" \
  -H "X-Actions: approval:create" \
  -H "Idempotency-Key: create-demo-1" \
  -d '{
    "sourceType": "publication",
    "sourceId": "pub_123",
    "title": "Instagram reel draft",
    "description": "Needs final approval",
    "reviewerUserIds": ["usr_1", "usr_2"]
  }'
```

## Безопасность данных

Сервис хранит и возвращает только необходимые идентификаторы и бизнес-поля. В аудит и outbox попадает allowlist полей. Обработчики validation/HTTP/internal ошибок не возвращают raw input, exception, headers или request body.
