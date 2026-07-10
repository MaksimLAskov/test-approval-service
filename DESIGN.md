# DESIGN

## Границы сервиса

Сервис владеет только процессом согласования. Publication, scenario, edit, external source, users и workspaces считаются внешними сущностями и представлены строковыми идентификаторами. Сервис не проверяет их существование: это задача будущей интеграции или API gateway/orchestrator.

## Модель данных

### approval_requests
Основной aggregate. Содержит workspace, ссылку на источник, заголовок, описание, reviewer IDs, статус и данные финального решения.

Статусы:

```text
pending -> approved
pending -> rejected
pending -> cancelled
```

Переходы из финальных состояний запрещены.

### idempotency_records
Хранит workspace, ключ, операцию, hash нормализованного payload и ранее сформированный response. Unique constraint защищает от дублей при конкурентных повторах.

### audit_logs
Append-only след успешных изменений: actor, action, from/to status, timestamp и небольшой allowlist metadata.

### outbox_events
Событие создаётся в той же транзакции, что и изменение aggregate. Отдельный publisher в будущем сможет читать неопубликованные записи, отправлять их в Kafka/RabbitMQ/NATS и ставить `published_at`.

## Workspace isolation

Workspace проверяется на двух уровнях:

1. `{workspace_id}` в URL должен совпадать с `X-Workspace-Id` auth-заглушки;
2. все запросы к aggregate содержат SQL predicate по `workspace_id`.

Поэтому знание чужого request ID не даёт доступ к заявке.

## Обработка повторов

Все изменяющие endpoints требуют `Idempotency-Key`. Scope: `(workspace_id, operation, key)`.

- тот же key + тот же payload: replay сохранённого ответа;
- тот же key + другой payload: `409`;
- конкурентная вставка: unique constraint, rollback и повторное чтение результата.

## Согласованность решений

Решение выполняется в транзакции и читает строку с `SELECT ... FOR UPDATE` в PostgreSQL. После проверки `pending` обновляются aggregate, audit log, outbox event и idempotency record, затем выполняется единый commit.

SQLite не даёт полной row-level locking семантики PostgreSQL, поэтому для конкурентных production-сценариев предполагается PostgreSQL.

## События

Текущие типы:

- `approval_request.created`;
- `approval_request.approved`;
- `approval_request.rejected`;
- `approval_request.cancelled`.

Payload намеренно минимальный и versioned (`eventVersion`). Секреты, токены, email, signed URLs, storage/provider payloads не добавляются.

## Известные компромиссы

- reviewer IDs хранятся JSON-массивом. Для сложных reviewer workflows лучше отдельная таблица `approval_reviewers`;
- сейчас итоговое решение одно на всю заявку. Если нужен quorum/решение каждого reviewer, модель надо расширить;
- outbox publisher не реализован, так как внешняя инфраструктура не требуется тестовым заданием;
- auth является локальной заглушкой и не проверяет подпись токена;
- нет retention/cleanup policy для idempotency records и outbox;
- pagination offset-based; при очень больших объёмах лучше cursor pagination.
