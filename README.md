# Kanban — багатокористувацька дошка завдань (FastAPI + SQLite + Nginx + Docker)

Легкий self-hosted Kanban-застосунок з авторизацією, ізольованими дошками для кожного користувача, світлою/темною темою, перетягуванням карток і колонок мишкою та готовою конфігурацією **Nginx (`80`/`443`) + Let's Encrypt** у Docker Compose.

---

## Можливості

- **Особисті дошки з авторизацією** — реєстрація, вхід, зміна пароля (із завершенням усіх активних сесій), адміністрування користувачів через CLI (`manage.py`).
- **Повноцінний Drag & Drop мишкою**:
  - перетягування карток між колонками та зміна їх порядку всередині колонки з підсвіткою точної позиції вставки;
  - перетягування самих колонок за заголовок (наприклад, швидко переставити `Ready for QA` між `In Progress` та `Done`).
- **Гнучкі колонки та WIP-ліміти** — базові колонки (`To Do`, `In Progress`, `Done`) створюються автоматично; можна додавати власні колонки, змінювати їх назву, позицію, WIP-ліміт та видаляти порожні додаткові колонки.
- **Світла та темна тема** — миттєве перемикання в шапці й на екрані входу (зберігається в `localStorage` та підхоплює системну тему браузера).
- **Пошук, фільтри та гарячі клавіші** — миттєвий пошук за назвою, описом і тегом (`/`), фільтр за пріоритетом і тегом, клавіша `N` для створення завдання, подвійний клік по картці для редагування.
- **Експорт та імпорт `.txt`** — резервування або перенесення завдань поточного користувача (до 5 МБ / 5000 завдань); повторний імпорт не створює дублів.
- **Розумний Nginx (`80`/`443`)** — працює по HTTP (`80`) одразу після `docker compose up -d`, а після випуску сертифіката Let's Encrypt автоматично переходить на HTTPS (`443`) з редіректом `HTTP → HTTPS` та автооновленням сертифікатів.

---

## Стек і архітектура

- **Frontend:** один файл `index.html` (чистий HTML/CSS/JS без важких фреймворків і етапу збірки)
- **Backend:** Python 3.12, FastAPI, Uvicorn (1 воркер), Pydantic
- **База даних:** SQLite (режим `WAL`, транзакції, зовнішні ключі)
- **Reverse proxy / TLS:** Nginx (`nginx:alpine`) на портах `80` та `443`
- **SSL-сертифікати:** Certbot (`certbot/certbot`, Let's Encrypt HTTP-01) з автоматичним оновленням
- **Контейнеризація:** Docker Compose

```text
Клієнт (HTTP :80 -> HTTPS :443, HTTP/2)
   │
   ▼
kanban-nginx (Nginx :80/:443, TLS 1.2/1.3, HSTS, gzip)
   │  X-Forwarded-Proto, X-Real-IP, X-Forwarded-For
   ▼
kanban-app (FastAPI + Uvicorn :8000, non-root)
   │
   ▼
data/kanban.db (SQLite WAL)
```

---

## Структура проєкту

```text
.
├── main.py                     # FastAPI-застосунок, API-маршрути, CSRF та security-middleware
├── db.py                       # Схема SQLite (users, sessions, columns, tasks) і транзакції
├── storage.py                  # Операції з дошкою, сортування карток/колонок, WIP, експорт/імпорт
├── security.py                 # Хешування паролів (scrypt), сесії (SHA-256), rate-limiter
├── manage.py                   # CLI для адміністрування користувачів
├── index.html                  # Вебінтерфейс Kanban (світла/темна тема, drag-and-drop, фільтри)
├── requirements.txt            # Python-залежності (fastapi, uvicorn)
├── Dockerfile                  # Образ бекенду (python:3.12-slim) з healthcheck
├── docker-compose.yml          # Сервіси kanban, nginx (80/443) та certbot (профіль ssl)
├── nginx/
│   ├── entrypoint.sh           # Автовибір HTTP/HTTPS конфігу та періодичний reload кожні 6 год
│   ├── http.conf.template      # Конфіг Nginx для HTTP (порт 80 + ACME challenge)
│   └── https.conf.template     # Конфіг Nginx для HTTPS (80 -> 443, TLS 1.2/1.3, HSTS)
├── data/                       # Каталог бази даних SQLite (монтується в контейнер)
├── .env.example                # Шаблон змінних середовища
├── .gitignore
├── LICENSE
└── README.md
```

---

## Швидкий старт (локально по HTTP)

Потрібні лише **Docker** та **Docker Compose v2**.

```bash
git clone https://github.com/merrclop/kanban.git
cd kanban
cp .env.example .env
```

Для локального запуску в `.env` вкажіть `DOMAIN=localhost` (якщо порт `80` на ПК зайнятий, змініть `HTTP_PORT=8080`, `HTTPS_PORT=8443`):

```bash
sudo chown -R "$(id -u):$(id -g)" data
docker compose up -d --build
curl -s http://localhost/health
# {"ok":true}
```

Відкрийте **`http://localhost`** (або `http://localhost:8080`, якщо змінювали `HTTP_PORT`) та зареєструйтесь.

---

## Розгортання на сервері з доменом і HTTPS (`80` / `443`)

### Крок 1. Налаштування DNS

У панелі вашого DNS-провайдера створіть **`A`-запис** для вашого домену (наприклад, `example.com` або `kanban.example.com`):

| Type | Host | Answer | TTL |
| --- | --- | --- | --- |
| `A` | `@` *(або піддомен, напр. `kanban`)* | `YOUR_SERVER_IP` | `300` |

Перевірте, що домен уже вказує на сервер:

```bash
dig +short example.com
```

### Крок 2. Відкриття портів на сервері

Відкрийте порти **`80/tcp`** і **`443/tcp`** у фаєрволі сервера та в панелі хмарного провайдера (Security Group / Firewall):

```bash
sudo ufw allow 80/tcp
sudo ufw allow 443/tcp
```

### Крок 3. Підготовка `.env` та запуск по HTTP

```bash
git clone https://github.com/merrclop/kanban.git
cd kanban
cp .env.example .env
```

Відредагуйте `.env`, вказавши ваш домен та UID/GID користувача (`id -u` і `id -g`):

```env
APP_UID=1000
APP_GID=1000
DOMAIN=example.com
HTTP_PORT=80
HTTPS_PORT=443
ALLOW_REGISTRATION=true
SESSION_DAYS=30
```

Виставте права на каталог `data/` та запустіть стек:

```bash
sudo chown -R "$(id -u):$(id -g)" data
docker compose up -d --build
```

Поки сертифіката немає, Nginx автоматично стартує в режимі HTTP (`80`) і вже готовий проходити перевірку Let's Encrypt (`/.well-known/acme-challenge/`). Перевірте:

```bash
curl -s http://example.com/health
# {"ok":true}
```

### Крок 4. Випуск SSL-сертифіката Let's Encrypt і перехід на HTTPS

Виконайте команду (підставте ваш домен і email для сповіщень Let's Encrypt):

```bash
docker compose --profile ssl run --rm --entrypoint certbot certbot certonly \
  --webroot -w /var/www/certbot \
  -d example.com \
  --email you@example.com \
  --agree-tos \
  --no-eff-email
```

> **Порада:** щоб спершу перевірити випуск без витрачання лімітів Let's Encrypt, додайте прапорець `--staging`.

Після успішного випуску перезапустіть `nginx` (він автоматично підхопить сертифікат і увімкне HTTPS на порту `443` із редіректом `80 → 443`) та запустіть контейнер автооновлення `certbot`:

```bash
docker compose restart nginx
docker compose --profile ssl up -d certbot
```

### Крок 5. Перевірка

```bash
docker compose ps
curl -s https://example.com/health
# {"ok":true}
```

Відкрийте **`https://example.com`** у браузері та створіть акаунт.

> **Автооновлення сертифікатів:** контейнер `kanban-certbot` перевіряє оновлення кожні 12 годин, а `kanban-nginx` перечитує сертифікати без простою кожні 6 годин.

---

## Щоденне обслуговування

```bash
# Оновити код і перезібрати образ
git pull
docker compose up -d --build

# Переглянути статус і логи
docker compose ps
docker compose logs -f
docker compose logs -f nginx
docker compose logs -f kanban

# Зупинити стек (включно з certbot, якщо запущений)
docker compose --profile ssl down
```

---

## Керування користувачами (CLI)

```bash
# Створити користувача (пароль вводиться інтерактивно)
docker compose exec kanban python manage.py create-user alice

# Змінити пароль користувача (завершує всі його активні сесії)
docker compose exec kanban python manage.py set-password alice

# Переглянути список користувачів і кількість їхніх завдань
docker compose exec kanban python manage.py list-users

# Видалити користувача разом з усіма його завданнями
docker compose exec kanban python manage.py delete-user alice
```

Щоб вимкнути самореєстрацію (акаунти створює лише адміністратор через `manage.py`), встановіть у `.env`:

```env
ALLOW_REGISTRATION=false
```

і застосуйте зміни: `docker compose up -d`.

---

## Змінні середовища (`.env`)

| Змінна | За замовчуванням | Опис |
| --- | --- | --- |
| `APP_UID` | `1000` | UID процесу в контейнері `kanban` (власник `data/`) |
| `APP_GID` | `1000` | GID процесу в контейнері `kanban` |
| `DOMAIN` | `localhost` | Домен (або кілька через пробіл, напр. `example.com www.example.com`) |
| `HTTP_PORT` | `80` | Зовнішній порт HTTP на хості |
| `HTTPS_PORT` | `443` | Зовнішній порт HTTPS на хості |
| `ALLOW_REGISTRATION` | `true` | Дозволити (`true`) чи заборонити (`false`) самореєстрацію |
| `SESSION_DAYS` | `30` | Тривалість життя сесії в днях |

---

## Дані, резервне копіювання та експорт/імпорт

- **База даних:** `data/kanban.db` (SQLite у режимі `WAL`).
- **Резервна копія (через зупинку контейнера):**
  ```bash
  docker compose stop kanban && cp -a data "data.bak.$(date +%F)" && docker compose start kanban
  ```
- **Онлайн-бекап без зупинки (якщо встановлений `sqlite3`):**
  ```bash
  sqlite3 data/kanban.db ".backup data/backup-$(date +%F).db"
  ```
- **Експорт / Імпорт `.txt` у вебінтерфейсі:** працює лише з даними поточного користувача. Файл містить по одному JSON-запису на рядок (`type: "column"` або `type: "task"`), ліміт — 5 МБ / 5000 завдань. Повторний імпорт не створює дублів.

---

## Безпека

- **Паролі:** `scrypt` (`N=16384, r=8, p=1`) із випадковою 16-байтною сіллю; для захисту від перебору існуючих логінів за часом використовується фіктивний хеш (`DUMMY_HASH`).
- **Сесії:** випадковий 256-бітний токен у `HttpOnly`-cookie (`SameSite=Lax`, `Secure` за HTTPS); у БД зберігається лише його `SHA-256`.
- **CSRF:** усі змінювальні запити (`POST`, `PATCH`, `DELETE`) вимагають заголовок `X-Requested-With: kanban`.
- **Rate-limiting:** максимум 5 невдалих входів на пару `IP + логін` (і 30 на IP) за 5 хв; максимум 10 реєстрацій з однієї IP за годину (один воркер Uvicorn тримає ліміти узгоджено в пам'яті).
- **Заголовки та TLS:** `Strict-Transport-Security`, `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: same-origin`, `Cache-Control: no-store` для `/api/*`, `server_tokens off`, TLS 1.2 / 1.3.
- **Мінімальна поверхня атаки:** Swagger/OpenAPI (`/docs`, `/redoc`, `/openapi.json`) вимкнено; бекенд працює не від `root` і не публікує порт на хост (доступний лише за Nginx).

---

## Основні API-маршрути

| Метод і шлях | Призначення |
| --- | --- |
| `GET /` | Вебінтерфейс Kanban |
| `GET /health` | Перевірка стану (`{"ok": true}`) |
| `GET /api/config` | Публічна конфігурація (`allow_registration`) |
| `POST /api/register`, `/api/login`, `/api/logout` | Реєстрація, вхід, вихід |
| `GET /api/me`, `POST /api/password` | Поточний користувач, зміна пароля |
| `GET /api/board` | Колонки та завдання поточного користувача |
| `POST /api/tasks`, `PATCH /api/tasks/{id}`, `DELETE /api/tasks/{id}` | Створення, редагування/переміщення (у т.ч. `position`), видалення завдання |
| `POST /api/columns`, `PATCH /api/columns/{id}`, `DELETE /api/columns/{id}` | Створення, редагування/перестановка, видалення колонки |
| `GET /api/export`, `POST /api/import` | Експорт та імпорт дошки у `.txt` |

---

## Часті проблеми (Troubleshooting)

- **`Permission denied` на `data/kanban.db`:** виконайте `sudo chown -R 1000:1000 data` (або підставте свої `APP_UID:APP_GID` з `.env`).
- **Порт `80` або `443` уже зайнятий:** перевірте `sudo ss -tlnp | grep -E ':(80|443)\b'` або для локального тестування вкажіть у `.env` інші `HTTP_PORT` / `HTTPS_PORT`.
- **Certbot не проходить перевірку домену:** переконайтеся, що `A`-запис домену вже вказує на IP сервера (`dig +short example.com`), порти `80` і `443` відкриті у фаєрволі сервера й хмарного провайдера, а `http://example.com/health` відповідає `{"ok":true}`.
- **Nginx після випуску сертифіката все ще працює по HTTP:** виконайте `docker compose restart nginx` і перевірте логи `docker compose logs nginx` (переконайтеся, що `DOMAIN` у `.env` збігається з доменом, переданим у `-d` для `certbot`).

---

## Ліцензія

[MIT](LICENSE)
