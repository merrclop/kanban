# Kanban — дошка завдань з авторизацією (FastAPI + SQLite + Nginx + Docker)

Легкий багатокористувацький Kanban-застосунок для обліку завдань у Docker. Кожен користувач має власну ізольовану дошку з колонками та завданнями. Стек працює автономно на порту **`8090` (HTTPS)**, не займає порти `80`/`443` і не конфліктує з іншими проєктами на тому ж сервері.

---

## Можливості

- **Ізольовані дошки для кожного користувача** — реєстрація, вхід, зміна пароля (із завершенням усіх активних сесій), адміністрування через CLI.
- **Колонки та WIP-ліміти** — базові колонки (`To Do`, `In Progress`, `Done`) створюються автоматично; можна додавати власні колонки (наприклад, «Ready for QA») із позицією та WIP-лімітом, а також видаляти порожні/додаткові колонки.
- **Завдання** — назва, опис, пріоритет (`low`, `medium`, `high`), тег, перетягування (drag-and-drop) та переміщення між колонками.
- **Експорт та імпорт `.txt`** — резервування або перенесення завдань поточного користувача у форматі JSON-рядків (до 5 МБ / 5000 завдань); повторний імпорт не створює дублів.
- **Один файл фронтенду** — чистий HTML/CSS/JS без важких фреймворків і збірок.
- **HTTPS «з коробки»** — Nginx із TLS 1.2/1.3, HTTP/2, HSTS та сертифікатом Let's Encrypt через DNS-01.

---

## Стек і архітектура

- **Backend:** Python 3.12, FastAPI, Uvicorn (1 воркер), Pydantic
- **База даних:** SQLite (режим `WAL`, транзакції, зовнішні ключі)
- **Reverse proxy / TLS:** Nginx (`nginx:alpine`) на порту `8090`
- **SSL-сертифікати:** Certbot (`certbot/certbot`) через DNS-01 (без порту `80`)
- **Контейнеризація:** Docker Compose

```text
Браузер (HTTPS :8090)
   │
   ▼
kanban-nginx (Nginx :8090 TLS -> внутрішня мережа Docker)
   │  X-Forwarded-Proto: https, X-Real-IP, X-Forwarded-For
   ▼
kanban-auth (FastAPI + Uvicorn :8000, non-root)
   │
   ▼
data/kanban.db (SQLite WAL)
```

---

## Структура проєкту

| Файл / тека | Призначення |
| --- | --- |
| `main.py` | FastAPI-застосунок, API-маршрути, CSRF- та security-middleware |
| `db.py` | Схема SQLite (`users`, `sessions`, `columns`, `tasks`), підключення та транзакції |
| `storage.py` | Бізнес-логіка дошки, колонок, WIP-лімітів, експорт/імпорт `.txt` |
| `security.py` | Хешування паролів (`scrypt`), серверні сесії (`SHA-256`), rate-limiter |
| `manage.py` | CLI для керування користувачами (`create-user`, `set-password`, `delete-user`, `list-users`) |
| `index.html` | Вебінтерфейс Kanban (вхід, реєстрація, дошка, модальні вікна) |
| `Dockerfile` | Образ бекенду (`python:3.12-slim`), healthcheck `/health`, запуск `uvicorn` |
| `docker-compose.yml` | Оркестрація `kanban`, `nginx` (`8090:8090`) та профільного `certbot` |
| `nginx/default.conf.template` | Шаблон конфігу Nginx для HTTPS на порту `8090` |
| `init-letsencrypt.sh` | Скрипт випуску/оновлення сертифіката Let's Encrypt через DNS-01 і запуску стеку |
| `.env.example` | Шаблон змінних середовища |
| `data/` | Каталог для бази `kanban.db` (монтується в контейнер) |
| `certbot/` | Локальне сховище сертифікатів Let's Encrypt (створюється скриптом, у `.gitignore`) |

---

## Покрокова інструкція запуску на сервері

Нижче приклад для домену **`kanban.crm-ads-sync-saas.dev`** і сервера **`9.205.153.108`**.

### Крок 1. Вимоги на сервері

Переконайтеся, що на сервері встановлені Docker та Docker Compose v2:

```bash
docker --version
docker compose version
```

### Крок 2. Налаштування DNS (Name.com)

У панелі керування DNS для `crm-ads-sync-saas.dev` додайте **`A`-запис**:

| Поле | Значення |
| --- | --- |
| **Type** | `A` |
| **Host** | `kanban` *(панель автоматично додасть `.crm-ads-sync-saas.dev`)* |
| **Answer** | `9.205.153.108` |
| **TTL** | `300` |

Перевірте, що запис оновився:

```bash
dig +short kanban.crm-ads-sync-saas.dev
# Очікуваний вивід: 9.205.153.108
```

### Крок 3. Відкриття порту `8090` у фаєрволі

Якщо на сервері активний `ufw` (або фаєрвол хмарного провайдера), відкрийте TCP-порт `8090`:

```bash
sudo ufw allow 8090/tcp
sudo ufw status
```

> Порти `80` та `443` цьому проєкту **не потрібні** — інші сервіси на сервері працюватимуть без змін.

### Крок 4. Підготовка проєкту та `.env`

Склонуйте репозиторій (або перейдіть у папку проєкту), створіть `.env` і налаштуйте права на папку `data`:

```bash
cp .env.example .env
```

Відредагуйте `.env`:

```env
APP_UID=1000
APP_GID=1000
ALLOW_REGISTRATION=true
SESSION_DAYS=30
DOMAIN=kanban.crm-ads-sync-saas.dev
LETSENCRYPT_EMAIL=your@email.com
```

Виставте власника для `data/` відповідно до `APP_UID`/`APP_GID` (перевірити свій UID/GID: `id -u` і `id -g`):

```bash
sudo chown -R "$(id -u):$(id -g)" data
```

### Крок 5. Випуск SSL-сертифіката Let's Encrypt (DNS-01) і запуск

Запустіть скрипт ініціалізації:

```bash
./init-letsencrypt.sh
```

> **Порада:** для пробного запуску без витрачання лімітів Let's Encrypt спершу можна виконати `STAGING=1 ./init-letsencrypt.sh`, а потім звичайний `./init-letsencrypt.sh`.

Під час виконання Certbot зупиниться й попросить створити **`TXT`-запис** у Name.com:

| Поле | Значення |
| --- | --- |
| **Type** | `TXT` |
| **Host** | `_acme-challenge.kanban` *(без `.crm-ads-sync-saas.dev`, панель додає його сама)* |
| **Answer** | рядок, який вивів Certbot у консолі |
| **TTL** | `300` |

1. Додайте цей `TXT`-запис у Name.com і зачекайте ~30–60 секунд.
2. За бажанням перевірте в іншій вкладці термінала, що запис уже видно в DNS:
   ```bash
   dig +short TXT _acme-challenge.kanban.crm-ads-sync-saas.dev
   ```
3. Поверніться в консоль із Certbot і натисніть `Enter`.
4. Після успішної перевірки скрипт автоматично збере та запустить контейнери `kanban-auth` і `kanban-nginx` на порту `8090`.
5. Тимчасовий `TXT`-запис `_acme-challenge.kanban` у Name.com після випуску сертифіката можна видалити.

### Крок 6. Перевірка роботи

```bash
docker compose ps
curl -s https://kanban.crm-ads-sync-saas.dev:8090/health
# Очікуваний вивід: {"ok":true}
```

Відкрийте у браузері **`https://kanban.crm-ads-sync-saas.dev:8090`** та створіть перший акаунт (або додайте користувача через CLI нижче).

---

## Щоденне обслуговування

### Перезапуск та оновлення коду

```bash
docker compose up -d --build
```

### Перегляд логів

```bash
docker compose logs -f
docker compose logs -f nginx
docker compose logs -f kanban
```

### Зупинка стеку

```bash
docker compose down
```

### Продовження SSL-сертифіката (раз на ~2–3 місяці)

Сертифікати Let's Encrypt діють 90 днів. Оскільки використовується ручний DNS-01, для продовження виконайте:

```bash
./init-letsencrypt.sh
```

Додайте новий `TXT`-запис `_acme-challenge.kanban` у Name.com, натисніть `Enter` — скрипт оновить сертифікат і перезавантажить Nginx без простою.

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

Щоб заборонити самостійну реєстрацію на екрані входу (акаунти створює лише адміністратор через `manage.py`), встановіть у `.env`:

```env
ALLOW_REGISTRATION=false
```

і перезапустіть контейнер: `docker compose up -d`.

---

## Змінні середовища (`.env`)

| Змінна | За замовчуванням | Опис |
| --- | --- | --- |
| `APP_UID` | `1000` | UID користувача всередині контейнера `kanban` |
| `APP_GID` | `1000` | GID користувача всередині контейнера `kanban` |
| `ALLOW_REGISTRATION` | `true` | Дозволити (`true`) або вимкнути (`false`) самореєстрацію |
| `SESSION_DAYS` | `30` | Тривалість життя сесії в днях |
| `DOMAIN` | `kanban.crm-ads-sync-saas.dev` | Домен для `server_name` і шляху до сертифікатів у Nginx |
| `LETSENCRYPT_EMAIL` | *(порожньо)* | Email для сповіщень Let's Encrypt про закінчення дії сертифіката |

---

## Дані, бекап та експорт/імпорт

- **База даних:** `data/kanban.db` (SQLite у режимі `WAL`).
- **Резервна копія (через зупинку стеку):**
  ```bash
  docker compose stop && cp -a data "data.bak.$(date +%F)" && docker compose start
  ```
- **Онлайн-бекап без зупинки (якщо встановлений `sqlite3`):**
  ```bash
  sqlite3 data/kanban.db ".backup data/backup-$(date +%F).db"
  ```
- **Експорт / Імпорт `.txt` у вебінтерфейсі:** працює лише з даними поточного користувача. Файл містить по одному JSON-об'єкту на рядок (`type: "column"` або `type: "task"`), обмеження — 5 МБ / 5000 завдань. Повторний імпорт не створює дублів.

---

## Безпека

- **Паролі:** `scrypt` (`N=16384, r=8, p=1`) із випадковою 16-байтною сіллю; для захисту від перебору існуючих логінів за часом використовується фіктивний хеш (`DUMMY_HASH`).
- **Сесії:** випадковий 256-бітний токен у `HttpOnly`-cookie (`SameSite=Lax`, `Secure` при HTTPS); у базі даних зберігається лише його `SHA-256`.
- **CSRF:** усі змінювальні запити (`POST`, `PATCH`, `DELETE`) вимагають заголовок `X-Requested-With: kanban`.
- **Rate-limiting:** максимум 5 невдалих входів на пару `IP + логін` (і 30 на IP) за 5 хвилин; максимум 10 реєстрацій з однієї IP за годину. Один воркер Uvicorn забезпечує узгодженість лімітів у пам'яті.
- **HTTP-заголовки та TLS:** `Strict-Transport-Security`, `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: same-origin`, `Cache-Control: no-store` для `/api/*`, `server_tokens off`, TLS 1.2 / 1.3.
- **Мінімальна поверхня атаки:** Swagger/OpenAPI (`/docs`, `/redoc`, `/openapi.json`) вимкнено; бекенд працює не від `root` і не публікує порт назовні (доступний лише через `nginx`).

---

## Основні API-маршрути

| Метод і шлях | Призначення |
| --- | --- |
| `GET /` | Вебінтерфейс Kanban |
| `GET /health` | Перевірка стану (`{"ok": true}`) |
| `GET /api/config` | Публічна конфігурація (`allow_registration`) |
| `POST /api/register` | Реєстрація та створення сесії |
| `POST /api/login` / `POST /api/logout` | Вхід / вихід |
| `GET /api/me` / `POST /api/password` | Поточний користувач / зміна пароля |
| `GET /api/board` | Колонки та завдання поточного користувача |
| `POST /api/tasks`, `PATCH /api/tasks/{id}`, `DELETE /api/tasks/{id}` | Створення, редагування/переміщення, видалення завдання |
| `POST /api/columns`, `DELETE /api/columns/{id}` | Додавання та видалення колонок |
| `GET /api/export`, `POST /api/import` | Експорт та імпорт дошки у `.txt` |

---

## Часті проблеми

- **`Permission denied` на `data/kanban.db`:** виконайте `sudo chown -R 1000:1000 data` (підставивши ваші `APP_UID:APP_GID` з `.env`).
- **Certbot не бачить `TXT`-запис:** перевірте, що в Name.com у полі **Host** вказано `_acme-challenge.kanban` (без дублювання `.crm-ads-sync-saas.dev`), і зачекайте ~1 хв перед натисканням `Enter`.
- **`nginx` не стартує через відсутність `fullchain.pem`:** перед першим `docker compose up -d` обов'язково запустіть `./init-letsencrypt.sh`, щоб створити сертифікати у `certbot/conf/`.
- **Не відкривається `https://kanban.crm-ads-sync-saas.dev:8090`:** перевірте, що порт `8090/tcp` відкритий у фаєрволі сервера та в панелі хмарного провайдера, а `docker compose ps` показує обидва контейнери у стані `Up (healthy)`.
