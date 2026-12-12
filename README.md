# Kanban з авторизацією (FastAPI + SQLite + Docker)

Кожен користувач бачить лише свою дошку: власні колонки (у т.ч. «Ready for QA» через «+») і завдання.

## Запуск
```bash
cp .env.example .env        # за потреби змініть APP_UID/APP_GID (id -u, id -g)
sudo chown -R 1000:1000 data   # якщо ваш uid не 1000 — підставте свій
docker compose up -d --build
curl -s http://127.0.0.1:8090/health
```
Відкрийте http://127.0.0.1:8090 (або через SSH-тунель / Nginx), зареєструйтесь.

## Користувачі з командного рядка
```bash
docker compose exec kanban python manage.py create-user alice
docker compose exec kanban python manage.py set-password alice
docker compose exec kanban python manage.py delete-user alice
docker compose exec kanban python manage.py list-users
```
`ALLOW_REGISTRATION=false` у `.env` вимикає самореєстрацію (тоді акаунти створює лише адмін).

## Дані
- База: `data/kanban.db` (SQLite, WAL). Бекап: `docker compose stop && cp -a data data.bak && docker compose start`
  або `sqlite3 data/kanban.db ".backup data/backup.db"`.
- Кнопки «Експорт .txt» / «Імпорт .txt» працюють з даними поточного користувача.
  Так можна перенести завдання зі старої версії (`tasks.txt`). Повторний імпорт дублів не створює.

## Nginx (HTTPS, підшлях /kanban/)
```nginx
location = /kanban { return 301 /kanban/; }
location /kanban/ {
    proxy_pass http://127.0.0.1:8090/;
    proxy_set_header Host $host;
    proxy_set_header X-Real-IP $remote_addr;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Proto $scheme;   # потрібно, щоб cookie отримала прапор Secure
    client_max_body_size 6m;
}
```

## Безпека (коротко)
Паролі: scrypt із сіллю. Сесії: випадковий токен у HttpOnly-cookie (SameSite=Lax, Secure за HTTPS),
у БД лише його SHA-256. CSRF: змінювальні запити вимагають заголовок `X-Requested-With`.
Ліміт: 5 невдалих входів на пару IP+логін за 5 хв. Swagger/OpenAPI вимкнено.
Один воркер uvicorn (ліміти спроб тримаються в пам'яті процесу).
