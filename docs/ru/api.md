# REST API

Интерактивная документация OpenAPI (Swagger) доступна на работающем сервере по адресу **`/api/docs`**.
Схема — `/api/openapi.json`. Все запросы и ответы — JSON. Ошибки возвращаются как `{"detail": "текст"}` или
`{"detail": {"message": "текст", ...}}`.

Если на сервере задан `ADMIN_TOKEN`, запросы на изменение банка задач, генерацию тестов, ИИ-провайдеров и ручной
запуск модулей требуют заголовок `X-Admin-Token: <токен>` (или `Authorization: Bearer <токен>`, если перед приложением нет базовой
авторизации nginx); без него — `401`. Состояние: `GET /api/auth/status`.

Длительные операции, то есть генерация тестов, прогон и сравнение, запускаются **фоновой задачей** и возвращают
`{"job_id": "…"}`. Состояние задачи — `GET /api/jobs/{job_id}?since=N`: статус, прогресс, этапы с временем, журнал
начиная с N-й записи и результат.

## Банк задач

| Метод и путь | Назначение |
|---|---|
| `GET /api/tasks` | список задач: номер, название, статус и число тестов |
| `POST /api/tasks` | создать задачу `{title, statement, reference_code, reference_language, input_spec?, time_limit_ms, memory_limit_mb, number?}` |
| `GET /api/tasks/{id}` | задача целиком, включая статистику последней генерации |
| `PUT /api/tasks/{id}` | изменить. При изменении условия, эталона или формата тесты помечаются `outdated` |
| `DELETE /api/tasks/{id}` | удалить вместе с тестами и попытками |
| `GET /api/tasks/{id}/tests?full=true` | тесты задачи (без `full` — сокращённые входы и ответы) |
| `POST /api/tasks/{id}/tests` | добавить тест `{input, expected?, description}`. Без `expected` ответ вычисляет эталон |
| `DELETE /api/tasks/{id}/tests/{test_id}` | удалить тест |
| `POST /api/tasks/{id}/tests/generate` | сгенерировать тесты `{engine, provider_id?, spec_engine, count, seed}` → `job_id` |
| `POST /api/tasks/{id}/spec/infer` | определить формат ввода сохранённой задачи `{engine, provider_id?}` |
| `POST /api/spec/infer` | определить формат ввода черновика `{statement, reference_code, reference_language, engine}` |
| `POST /api/spec/validate` | проверить спецификацию `{spec}` → `{ok, error?, normalized?}` |

## Практика (шаги блокируются)

| Метод и путь | Назначение | Требуется |
|---|---|---|
| `POST /api/practice/check` | проверить схему `{task_id, flowchart, engine, provider_id?}` → `{attempt_id, status, report}` | — |
| `POST /api/practice/attempts/{id}/pseudocode` | построить псевдокод `{engine?, provider_id?}` | проверка без ошибок |
| `POST /api/practice/attempts/{id}/translate` | перевести в код `{language, engine?, provider_id?}` | псевдокод |
| `POST /api/practice/attempts/{id}/run` | прогнать тесты `{engine?}` → `job_id` | код компилируется |
| `GET /api/practice/attempts/{id}` | состояние попытки | — |
| `GET /api/practice/tasks/{task_id}/latest` | последняя попытка по задаче | — |

Если предыдущий шаг не пройден, ответ будет `409 {"detail": {"message": "...", "required_step": "checked"}}`.
Ошибка структуры на шаге псевдокода приходит как `422 {"detail": {"message": "...", "node_ids": [...]}}`: эти блоки
нужно подсветить.

## Модули

| Метод и путь | Назначение |
|---|---|
| `GET /api/modules` | все модули: описание, JSON-схемы входа и выхода, движки с доступностью, связи, цепочки |
| `GET /api/modules/{id}` | один модуль |
| `POST /api/modules/{id}/run` | выполнить `{input, engine, provider_id?}` → `job_id` |
| `POST /api/modules/{id}/compare` | сравнить `{input, variants: [{engine, provider_id?}]}` → `job_id`, результат — `Comparison` |
| `GET /api/modules/{id}/sample-input?task_id=&language=` | готовые входные данные модуля из задачи банка |
| `GET /api/rules` | обучающие правила проверки |
| `GET /api/schema/fcj` | JSON Schema формата FCJ |
| `GET /api/languages` | языки и их доступность на сервере |
| `GET /api/jobs/{id}?since=N`, `POST /api/jobs/{id}/cancel` | фоновые задачи |
| `GET /api/health` | состояние сервера |

## ИИ-провайдеры

| Метод и путь | Назначение |
|---|---|
| `GET /api/ai/presets` | каталог: квоты, доступность, адреса, модели |
| `GET /api/ai/providers` | подключённые провайдеры (ключ маскирован) и расход за сегодня |
| `POST /api/ai/providers` | подключить `{preset, name?, base_url?, api_key?, model?, extra?, is_default?}` |
| `PUT /api/ai/providers/{id}` | изменить. `api_key: ""` удаляет ключ, отсутствие поля сохраняет текущий |
| `DELETE /api/ai/providers/{id}` | удалить |
| `POST /api/ai/providers/{id}/test` | тестовый запрос → `{ok, latency_ms, model, answer}` или `{ok: false, error}` |
| `GET /api/ai/providers/{id}/models` | модели, доступные у провайдера |

## Пример: весь конвейер из командной строки

```bash
B=http://127.0.0.1:8010
A=$(curl -s -X POST $B/api/practice/check -H 'Content-Type: application/json' \
     -d "{\"task_id\": 1, \"flowchart\": $(cat examples/schemas/01.json)}" | jq .attempt_id)
curl -s -X POST $B/api/practice/attempts/$A/pseudocode -H 'Content-Type: application/json' -d '{}' | jq -r .pseudocode
curl -s -X POST $B/api/practice/attempts/$A/translate -H 'Content-Type: application/json' -d '{"language":"cpp"}' | jq -r .code
JOB=$(curl -s -X POST $B/api/practice/attempts/$A/run -H 'Content-Type: application/json' -d '{}' | jq -r .job_id)
until curl -s $B/api/jobs/$JOB | jq -e '.status == "done" or .status == "failed"' > /dev/null; do sleep 0.5; done
curl -s $B/api/jobs/$JOB | jq '.result | {percent, verdict, max_time_ms, max_memory_kb}'
```
