# Kanban — дошка завдань з авторизацією (FastAPI + SQLite + Caddy + Docker)

Легкий багатокористувацький Kanban-застосунок для обліку завдань у Docker. Кожен користувач має власну ізольовану дошку з колонками та завданнями. Зовнішній доступ і **повністю автоматичний HTTPS (Let's Encrypt без ручних сертифікатів)** працюють через спільний reverse proxy **Caddy** на портах `80`/`443`, який обслуговує всі проєкти на сервері.

---

## Можливості

- **Ізольовані дошки для кожного користувача** — реєстрація, вхід, зміна пароля (із завершенням усіх активних сесій), адміністрування через CLI.
- **Перетягування мишкою (drag-and-drop)** — перетягування карток між колонками та зміна їх порядку всередині колонки з точною лінією вставки; перетягування самих колонок (наприклад, швидко переставити `Ready for QA` між `In Progress` та `Done`).
- **Колонки та WIP-ліміти** — базові колонки (`To Do`, `In Progress`, `Done`) створюються автоматично; можна додавати власні колонки, редагувати назву, позицію й WIP-ліміт.
- **Світла та темна тема** — перемикання в шапці та на екрані входу (зберігається в `localStorage`, підхоплює системну тему).
- **Пошук і фільтри** — швидкий пошук (`/`), фільтр за пріоритетом і тегом, клавіша `N` для нового завдання, подвійний клік по картці для редагування.
- **Експорт та імпорт `.txt`** — резервування або перенесення завдань поточного користувача у форматі JSON-рядків (до 5 МБ / 5000 завдань); повторний імпорт не створює дублів.
- **Автоматичний HTTPS без ручних сертифікатів** — Caddy на `80`/`443` сам випускає й оновлює сертифікати Let's Encrypt для всіх доменів на сервері.

---

## Стек і архітектура

- **Reverse proxy / Auto-HTTPS:** Caddy 2 (`caddy:2-alpine`) на портах `80` / `443` (спільна мережа `proxy`)
- **Backend:** Python 3.12, FastAPI, Uvicorn (1 воркер), Pydantic
- **База даних:** SQLite (режим `WAL`, транзакції, зовнішні ключі)
- **Фронтенд:** один файл `index.html` без важких фреймворків

```text
Браузер (HTTPS :443, HTTP/2, HTTP/3)
   │
   ▼
shared-caddy (Caddy :80/:443 — авто-HTTPS для всіх доменів сервера)
   ├── kanban.crm-ads-sync-saas.dev  ──► kanban-auth:8000 (SQLite WAL)
   ├── crm-ads-sync-saas.dev         ──► <контейнер іншого проєкту>
   └── saas.crm-ads-sync-saas.dev    ──► <контейнер saas-проєкту>
```

---

## Структура проєкту

| Файл / тека | Призначення |
| --- | --- |
| `main.py` | FastAPI-застосунок, API-маршрути, CSRF- та security-middleware |
| `db.py` | Схема SQLite (`users`, `sessions`, `columns`, `tasks`), підключення та транзакції |
| `storage.py` | Бізнес-логіка дошки, колонок, сортування, WIP-лімітів, експорт/імпорт `.txt` |
| `security.py` | Хешування паролів (`scrypt`), серверні сесії (`SHA-256`), rate-limiter |
| `manage.py` | CLI для керування користувачами (`create-user`, `set-password`, `delete-user`, `list-users`) |
| `index.html` | Вебінтерфейс Kanban (світла/темна тема, drag-and-drop карток і колонок, пошук/фільтри) |
| `Dockerfile` | Образ бекенду (`python:3.12-slim`), healthcheck `/health`, запуск `uvicorn` |
| `docker-compose.yml` | Стек Kanban, підключений до спільної мережі `proxy` (та `127.0.0.1:8090` локально) |
| `proxy/docker-compose.yml` | Спільний контейнер Caddy (`80`/`443`) для всіх проєктів на сервері |
| `proxy/Caddyfile` | Конфігурація маршрутизації доменів і автоматичного HTTPS у Caddy |
| `.env.example` | Шаблон змінних середовища |
| `data/` | Каталог для бази `kanban.db` |

---

## Покрокова інструкція запуску на сервері

### Крок 1. DNS (Name.com)

Переконайтеся, що для всіх потрібних доменів створені `A`-записи на IP сервера `9.205.153.108`:

| Type | Host | Answer | TTL |
| --- | --- | --- | --- |
| `A` | `@` (`crm-ads-sync-saas.dev`) | `9.205.153.108` | `300` |
| `A` | `saas` (`saas.crm-ads-sync-saas.dev`) | `9.205.153.108` | `300` |
| `A` | `kanban` (`kanban.crm-ads-sync-saas.dev`) | `9.205.153.108` | `300` |

### Крок 2. Порти на сервері

У фаєрволі сервера та хмарного провайдера мають бути відкриті стандартні вебпорти **`80/tcp`** та **`443/tcp`** (і за бажанням `443/udp` для HTTP/3). Порт `8090` назовні відкривати **не потрібно**.

### Крок 3. Створіть спільну Docker-мережу `proxy` (одноразово)

```bash
docker network create proxy
```

### Крок 4. Запустіть Kanban

```bash
cd ~/kanban
cp .env.example .env           # за потреби змініть APP_UID/APP_GID (id -u, id -g)
sudo chown -R "$(id -u):$(id -g)" data
docker compose up -d --build
curl -s http://127.0.0.1:8090/health
# Очікуваний вивід: {"ok":true}
```

### Крок 5. Запустіть спільний Caddy reverse proxy

Винесіть папку `proxy/` в окрему теку на сервері (щоб вона була спільною для всіх проєктів, наприклад `~/proxy`):

```bash
cp -r ~/kanban/proxy ~/proxy
cd ~/proxy
docker compose up -d
```

> Перед запуском Caddy переконайтеся, що жоден інший контейнер не займає порти `80`/`443` на хості (у інших проєктах приберіть `ports: 80:.../443:...` і підключіть їх до мережі `proxy`, як показано нижче).

Caddy **автоматично** отримає сертифікат Let's Encrypt для `kanban.crm-ads-sync-saas.dev` і буде оновлювати його самостійно.

### Крок 6. Перевірка

```bash
curl -s https://kanban.crm-ads-sync-saas.dev/health
# Очікуваний вивід: {"ok":true}
```

Відкрийте у браузері **`https://kanban.crm-ads-sync-saas.dev`** (чистий HTTPS без `:8090`) та зареєструйтесь.

---

## Як підключити інші проєкти (`crm-ads-sync-saas.dev` і `saas.crm-ads-sync-saas.dev`) до цього ж Caddy

1. У `docker-compose.yml` вашого іншого проєкту:
   - Приберіть публікацію портів `80` і `443` на хост (вони тепер належать `shared-caddy`).
   - Додайте вебконтейнер проєкту в зовнішню мережу `proxy`:
     ```yaml
     services:
       web:
         container_name: crm-web
         networks:
           - default
           - proxy

     networks:
       proxy:
         name: proxy
         external: true
     ```
   - Перезапустіть той проєкт: `docker compose up -d`.
2. У `~/proxy/Caddyfile` розкоментуйте блоки та вкажіть імена контейнерів і їх внутрішні порти:
   ```caddyfile
   crm-ads-sync-saas.dev {
   	encode zstd gzip
   	reverse_proxy crm-web:3000
   }

   saas.crm-ads-sync-saas.dev {
   	encode zstd gzip
   	reverse_proxy saas-web:80
   }
   ```
3. Перезавантажте Caddy без простою:
   ```bash
   cd ~/proxy && docker compose exec caddy caddy reload --config /etc/caddy/Caddyfile
   ```
   Caddy сам випустить і надалі оновлюватиме HTTPS-сертифікати для всіх доданих доменів.

---

## Щоденне обслуговування

```bash
# Оновити й перезібрати Kanban
cd ~/kanban && docker compose up -d --build

# Логи Kanban / Caddy
cd ~/kanban && docker compose logs -f kanban
cd ~/proxy && docker compose logs -f caddy
```

---

## Керування користувачами (CLI)

```bash
docker compose exec kanban python manage.py create-user alice
docker compose exec kanban python manage.py set-password alice
docker compose exec kanban python manage.py list-users
docker compose exec kanban python manage.py delete-user alice
```

`ALLOW_REGISTRATION=false` у `.env` вимикає самостійну реєстрацію (тоді акаунти створює лише адміністратор через `manage.py`).

---

## Змінні середовища (`.env`)

| Змінна | За замовчуванням | Опис |
| --- | --- | --- |
| `APP_UID` | `1000` | UID користувача всередині контейнера `kanban` |
| `APP_GID` | `1000` | GID користувача всередині контейнера `kanban` |
| `ALLOW_REGISTRATION` | `true` | Дозволити (`true`) або вимкнути (`false`) самореєстрацію |
| `SESSION_DAYS` | `30` | Тривалість життя сесії в днях |

---

## Дані, бекап та експорт/імпорт

- **База даних:** `data/kanban.db` (SQLite у режимі `WAL`).
- **Резервна копія:**
  ```bash
  docker compose stop && cp -a data "data.bak.$(date +%F)" && docker compose start
  # або онлайн:
  sqlite3 data/kanban.db ".backup data/backup-$(date +%F).db"
  ```
- **Експорт / Імпорт `.txt` у вебінтерфейсі:** працює з даними поточного користувача (до 5 МБ / 5000 завдань); повторний імпорт дублів не створює.

---

## Безпека

- **Паролі:** `scrypt` (`N=16384, r=8, p=1`) із випадковою сіллю та фіктивним хешем (`DUMMY_HASH`).
- **Сесії:** випадковий токен у `HttpOnly`-cookie (`SameSite=Lax`, `Secure` за HTTPS); у БД зберігається лише його `SHA-256`.
- **CSRF:** змінювальні запити (`POST`, `PATCH`, `DELETE`) вимагають заголовок `X-Requested-With: kanban`.
- **Rate-limiting:** 5 невдалих входів на пару `IP + логін` (і 30 на IP) за 5 хв; 10 реєстрацій з IP за годину (один воркер Uvicorn).
- **HTTP-заголовки та TLS:** `Strict-Transport-Security`, `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: same-origin`, `Cache-Control: no-store` для `/api/*`; Swagger/OpenAPI вимкнено; бекенд працює не від `root`.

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
| `POST /api/columns`, `PATCH /api/columns/{id}`, `DELETE /api/columns/{id}` | Додавання, редагування/перестановка колонки, видалення |
| `GET /api/export`, `POST /api/import` | Експорт та імпорт дошки у `.txt` |
