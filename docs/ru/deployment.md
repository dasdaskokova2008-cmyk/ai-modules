# Развёртывание

## Требования

| Компонент | Версия | Для чего |
|---|---|---|
| Docker + Compose v2 | 24+ | рекомендуемый способ, всё остальное внутри образа |
| *или* Python | 3.9+ (рекомендуется 3.12) | сервер |
| Node.js + npm | 18+ | сборка интерфейса и запуск программ на JavaScript |
| g++ / gcc | любой с C++17 | C++ и запускатель тестирующей системы |
| JDK | 17+ | Java |

Минимальные ресурсы: 1 vCPU, 1 ГБ ОЗУ, 2 ГБ диска (образ около 1,3 ГБ из-за компиляторов).
Рекомендуется 2 vCPU и 2 ГБ: тесты выполняются параллельно.

## Локально

### Вариант 1. Docker Compose

```bash
git clone git@git.angelojack.xyz:angelo_jack/ai-modules.git
cd ai-modules
cp .env.example .env        # необязательно: ключи ИИ, порт и др.
docker compose up -d --build
```

Откройте http://127.0.0.1:8010. При первом старте загрузятся 6 примеров задач, сгенерируются тесты
(несколько секунд) и подключатся бесплатные ИИ без ключа. Данные хранятся в томе `app-data`.

```bash
docker compose logs -f      # журнал
docker compose down         # остановить (данные сохранятся)
```

### Вариант 2. Без Docker (для разработки)

```bash
make setup                  # python3 -m venv backend/.venv, pip install, npm ci
make build                  # собрать интерфейс в frontend/dist
make dev-backend            # http://127.0.0.1:8010 (API + собранный интерфейс)
```

Для разработки интерфейса с горячей перезагрузкой запустите в двух терминалах:

```bash
make dev-backend            # API на :8010
make dev-frontend           # интерфейс на http://127.0.0.1:5173, /api проксируется на :8010
```

Тесты:

```bash
make test                   # pytest: ~120 тестов, включая сквозные через API на всех языках
make typecheck              # проверка типов TypeScript
```

## На сервере (Ubuntu/Debian)

### Вариант 0. Скрипт `deploy/ship.sh` (одной командой с машины разработчика)

Скрипт доставляет код по SSH через rsync, собирает и запускает контейнер, настраивает nginx, базовую авторизацию
и HTTPS. На сервере нужны Docker с Compose, nginx, certbot и пользователь с `sudo` без пароля и в группе `docker`.
Доступ сервера к git-репозиторию не нужен.

```bash
# первый раз: .env со случайным ADMIN_TOKEN, файл паролей, сайт nginx, сертификат Let's Encrypt
DEPLOY_HOST=user@server DEPLOY_DOMAIN=ai.example.ru deploy/ship.sh setup
# обновление кода (данные в томе сохраняются)
deploy/ship.sh
# состояние и журнал
deploy/ship.sh status
deploy/ship.sh logs
```

Параметры по умолчанию: `DEPLOY_HOST=pepper@pepper.dabb.ru`, `DEPLOY_DIR=/var/www/ai-modules`,
`DEPLOY_DOMAIN=ai-modules.angelojack.xyz`, `DEPLOY_PORT=8010` (приложение слушает только `127.0.0.1`).

Что делает `setup`:
- создаёт `$DEPLOY_DIR/app/.env` только при первом запуске. В нём случайный `ADMIN_TOKEN`, `PRACTICE_AI_CODE=0`
  и порт на `127.0.0.1`. Токен печатается один раз;
- создаёт `/etc/nginx/ai-modules.htpasswd` для базовой авторизации, логин `aimodules` со случайным паролем.
  Тоже только при первом запуске, пароль печатается один раз;
- ставит сайт из шаблона `deploy/nginx-site.conf` и `deploy/nginx-proxy.conf`. Если `nginx -t` не проходит,
  сайт отключается, чтобы не сломать соседние сайты на общем сервере;
- выпускает или переиспользует сертификат certbot и включает редирект на HTTPS.

**Базовая авторизация** закрывает весь стенд, кроме `/.well-known/acme-challenge/`: через этот путь продлевается
сертификат. Сменить пароль или добавить пользователя можно так:

```bash
ssh user@server 'printf "%s:%s\n" newuser "$(openssl passwd -apr1 "новый-пароль")" | sudo tee -a /etc/nginx/ai-modules.htpasswd && sudo systemctl reload nginx'
```

Чтобы снять базовую авторизацию, удалите строки `auth_basic` из `deploy/nginx-site.conf` и выполните `deploy/ship.sh setup`.

### Вариант 1. Docker Compose + nginx + HTTPS вручную

```bash
# 1. Docker
curl -fsSL https://get.docker.com | sh

# 2. Приложение
sudo mkdir -p /opt && cd /opt
sudo git clone git@git.angelojack.xyz:angelo_jack/ai-modules.git && cd ai-modules
sudo cp .env.example .env && sudo nano .env      # ключи ИИ, APP_PORT=127.0.0.1:8010
sudo docker compose up -d --build

# 3. nginx как обратный прокси
sudo apt install -y nginx
sudo cp deploy/nginx.conf /etc/nginx/sites-available/ai-modules
sudo nano /etc/nginx/sites-available/ai-modules  # server_name ваш-домен
sudo ln -s /etc/nginx/sites-available/ai-modules /etc/nginx/sites-enabled/
sudo nginx -t && sudo systemctl reload nginx

# 4. HTTPS (Let's Encrypt)
sudo apt install -y certbot python3-certbot-nginx
sudo certbot --nginx -d ваш-домен
```

В `deploy/nginx.conf` увеличены таймауты прокси до 300 с: бесплатные ИИ-модели могут отвечать 1–2 минуты.
Порт приложения лучше не открывать наружу. В `.env` можно задать `APP_PORT=127.0.0.1:8010`, чтобы
слушать только локальный интерфейс.

### Вариант 2. systemd без Docker

```bash
sudo apt install -y python3-venv python3-pip g++ default-jdk-headless nodejs npm git
sudo useradd --system --create-home --home-dir /opt/ai-modules aimodules
sudo -u aimodules git clone git@git.angelojack.xyz:angelo_jack/ai-modules.git /opt/ai-modules
cd /opt/ai-modules
sudo -u aimodules python3 -m venv backend/.venv
sudo -u aimodules backend/.venv/bin/pip install -r backend/requirements.txt
sudo -u aimodules bash -c "cd frontend && npm ci && npm run build"
sudo mkdir -p /var/lib/ai-modules && sudo chown aimodules /var/lib/ai-modules
sudo cp deploy/ai-modules.service /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now ai-modules
```

Далее настройте nginx так же, как в варианте 1.

### Обновление

```bash
cd /opt/ai-modules && git pull
sudo docker compose up -d --build          # Docker
# или: pip install -r ..., npm ci && npm run build, systemctl restart ai-modules
```

Схема базы создаётся и дополняется автоматически при старте.

### Резервное копирование

Все данные лежат в одном файле SQLite: задачи, тесты, попытки, ключи ИИ.

```bash
# Docker: том app-data
docker compose exec app python -c "import sqlite3; s=sqlite3.connect('/data/app.db'); d=sqlite3.connect('/data/backup.db'); s.backup(d)"
docker cp ai-modules:/data/backup.db ./backup-$(date +%F).db
# systemd: sqlite3 /var/lib/ai-modules/app.db ".backup backup.db"
```

## Настройки (переменные окружения)

| Переменная | По умолчанию | Описание |
|---|---|---|
| `DATA_DIR` | `./data` (в Docker `/data`) | каталог базы SQLite и служебных файлов |
| `DATABASE_URL` | `sqlite:///$DATA_DIR/app.db` | строка подключения SQLAlchemy |
| `FRONTEND_DIST` | `frontend/dist` | каталог собранного интерфейса |
| `CORS_ORIGINS` | `http://localhost:5173` | источники для CORS, через запятую |
| `SEED_EXAMPLES` | `1` | загрузить примеры задач при первом старте |
| `SEED_KEYLESS_PROVIDERS` | `1` | подключить OVHcloud и Kilo без ключа |
| `RUNNER_WORKERS` | `4` | число параллельно выполняемых тестов |
| `RUNNER_NPROC` | — | лимит процессов для программ (Linux), например `64` |
| `DEFAULT_TIME_LIMIT_MS`, `DEFAULT_MEMORY_LIMIT_MB` | `2000`, `256` | лимиты по умолчанию |
| `SANDBOX_IMAGE` | `ai-modules:latest` | образ для движка «Контейнер Docker» |
| `AIM_LAUNCHER` | собирается автоматически | путь к запускателю тестирующей системы (`0` — отключить) |
| `LLM_TIMEOUT_S` | `90` | таймаут запроса к ИИ |
| `ADMIN_TOKEN` | — | если задан, действия преподавателя и администратора требуют токен: изменение банка задач, генерация тестов, ИИ-провайдеры, ручной запуск модулей. Практика остаётся открытой |
| `PRACTICE_AI_ENGINES` | `1` | `0` — запретить ИИ-движки в практике (только детерминированные) |
| `PRACTICE_AI_CODE` | `1` | `0` — запретить в практике только перевод кода с помощью ИИ: такой код исполняется сервером |
| `FORCE_RUNNER_ENGINE` | — | например `docker`: все прогоны практики только в изолированном контейнере |
| `GIGACHAT_AUTH_KEY`, `OPENROUTER_API_KEY`, `ZAI_API_KEY`, `CLOUDFLARE_API_TOKEN` + `CLOUDFLARE_ACCOUNT_ID`, `OLLAMA_BASE_URL` | — | автоподключение провайдеров при первом старте |
| `<PRESET>_MODEL` | — | модель для автоподключённого провайдера, например `GIGACHAT_MODEL=GigaChat-2` |

## Безопасность

### Доступ

Аутентификации пользователей в приложении нет: оно рассчитано на класс или группу. Для сервера, доступного из
интернета, обязательно задайте **`ADMIN_TOKEN`** — длинную случайную строку, например `openssl rand -hex 24`.
Тогда изменение банка задач, генерация тестов, подключение ИИ-провайдеров и ручной запуск модулей потребуют токен.
Браузер спросит его один раз и запомнит. Без токена любой посетитель смог бы, например, зарегистрировать «ИИ-провайдера»
со своим адресом и заставить сервер выполнить произвольный код.

Дополнительно можно:
- `PRACTICE_AI_CODE=0` — запретить в практике перевод кода с помощью ИИ, сохранив остальные ИИ-движки.
  Остальные ИИ-результаты (замечания, псевдокод, тесты) проверяются парсерами и не исполняются как есть;
- `PRACTICE_AI_ENGINES=0` — запретить ИИ-движки в практике полностью. Подпись блока может содержать инструкцию для модели
  (prompt injection), а код, написанный ИИ-переводчиком, затем исполняется;
- `FORCE_RUNNER_ENGINE=docker` — выполнять все программы практики только в одноразовых контейнерах;
- закрыть сайт целиком паролем средствами nginx (`auth_basic`).

### Исполнение кода

Тестирующая система запускает эталонные решения преподавателей и код, сгенерированный из схем. ИИ-транслятор
может вернуть произвольный код.

- Каждая программа выполняется в отдельном временном каталоге отдельным процессом. Ограничения: время CPU,
  адресное пространство (Linux), размер файлов, без core-дампов, при `RUNNER_NPROC` — число процессов.
- В Docker-образе приложение работает от непривилегированного пользователя, а у контейнера ограничены
  число процессов (`pids_limit`) и память (`mem_limit`).
- Для максимальной изоляции используйте движок тестирующей системы **«Контейнер Docker»**. Каждый прогон идёт
  в одноразовом контейнере без сети (`--network none`), с ограничением памяти, CPU и процессов. Он доступен,
  когда приложение запущено на хосте с Docker (вариант systemd) и образ `ai-modules:latest` собран. Изнутри контейнера
  для этого нужен доступ к Docker-сокету. Это даёт контейнеру права на хост, поэтому такой режим по умолчанию
  не включён.
- Сервер работает одним процессом (`--workers 1`): фоновые задачи хранятся в памяти процесса.

## Если что-то не работает

| Симптом | Решение |
|---|---|
| `docker compose up`: «port is already allocated» или по адресу открывается чужое приложение | Порт занят другим сервисом. Задайте другой: `APP_PORT=8020` в `.env` (Docker) или `make dev-backend PORT=8020`. Проверить, кто занял порт: `lsof -nP -iTCP:8010 -sTCP:LISTEN`. Открывайте `127.0.0.1`, а не `localhost`: `localhost` может вести на IPv6-адрес, где слушает другой сервис |
| Язык помечен «нет на сервере» | Установите компилятор: `g++`, `default-jdk-headless`, `nodejs`. Проверить: `GET /api/health` |
| ИИ-движки «недоступен: Не подключён ни один ИИ-провайдер» | Подключите провайдера на странице «ИИ-провайдеры» |
| «Проверить подключение» — HTTP 401/403 | Неверный ключ или регион не поддерживается. Выберите другого провайдера |
| Ответ ИИ идёт очень долго | Бесплатные модели работают медленно. Выберите OVHcloud (Mistral Small) или подключите GigaChat |
| 504 через nginx при ИИ-запросах | Увеличьте `proxy_read_timeout`, см. `deploy/nginx.conf` |
| Память программ на Linux около 100 МБ | Не собран запускатель: нужен `gcc` (`AIM_LAUNCHER`). В Docker-образе он собран заранее |
