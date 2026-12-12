import os
import sqlite3
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal, Optional

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

import storage
from db import db, init_db
from security import (DUMMY_HASH, Limiter, SESSION_DAYS, create_session, delete_session,
                      get_user_by_token, hash_password, purge_expired, validate_password,
                      validate_username, verify_password)

BASE = Path(__file__).parent
COOKIE = "kanban_session"
ALLOW_REGISTRATION = os.getenv("ALLOW_REGISTRATION", "true").lower() in ("1", "true", "yes")
MAX_IMPORT_BYTES = 5 * 1024 * 1024

login_limiter = Limiter(window=300)    # невдалі входи
reg_limiter = Limiter(window=3600)     # реєстрації з однієї IP


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    with db(write=True) as conn:
        purge_expired(conn)
    yield


# Swagger/OpenAPI вимкнені: менше поверхні для атаки
app = FastAPI(title="Kanban", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


@app.middleware("http")
async def guard(request: Request, call_next):
    # CSRF: змінювальні запити приймаємо лише з нашим заголовком (крос-сайтова форма його не поставить)
    if request.method not in ("GET", "HEAD", "OPTIONS") and request.headers.get("x-requested-with") != "kanban":
        return JSONResponse({"detail": "CSRF-перевірку не пройдено"}, status_code=403)
    resp = await call_next(request)
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["Referrer-Policy"] = "same-origin"
    if request.url.path.startswith("/api/"):
        resp.headers["Cache-Control"] = "no-store"
    return resp


# ---------- моделі ----------
Priority = Literal["low", "medium", "high"]


class Credentials(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=128)


class PasswordChange(BaseModel):
    old_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=1, max_length=128)


class TaskIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    description: str = Field("", max_length=5000)
    priority: Priority = "medium"
    tag: str = Field("", max_length=50)
    column: str = "todo"


class TaskPatch(BaseModel):
    title: Optional[str] = Field(None, min_length=1, max_length=200)
    description: Optional[str] = Field(None, max_length=5000)
    priority: Optional[Priority] = None
    tag: Optional[str] = Field(None, max_length=50)
    column: Optional[str] = None
    position: Optional[int] = Field(None, ge=1)


class ColumnIn(BaseModel):
    title: str = Field(min_length=1, max_length=60)
    position: Optional[int] = Field(None, ge=1, description="1 = перша; порожньо = в кінець")
    wip_limit: Optional[int] = Field(None, ge=1)


class ColumnPatch(BaseModel):
    title: Optional[str] = Field(None, min_length=1, max_length=60)
    position: Optional[int] = Field(None, ge=1)
    wip_limit: Optional[int] = Field(None, ge=0)


# ---------- допоміжне ----------
def client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def set_cookie(request: Request, response: Response, token: str) -> None:
    response.set_cookie(COOKIE, token, max_age=SESSION_DAYS * 86400, httponly=True,
                        samesite="lax", secure=request.url.scheme == "https", path="/")


def current_user(request: Request) -> dict:
    token = request.cookies.get(COOKIE)
    user = None
    if token:
        with db() as conn:
            user = get_user_by_token(conn, token)
    if not user:
        raise HTTPException(401, "Потрібен вхід")
    return user


def call(fn, *args, write: bool = False, **kwargs):
    try:
        with db(write=write) as conn:
            return fn(conn, *args, **kwargs)
    except LookupError as e:
        raise HTTPException(404, str(e.args[0]))
    except storage.WipLimitError as e:
        raise HTTPException(409, str(e))
    except ValueError as e:
        raise HTTPException(400, str(e))


# ---------- сторінка ----------
@app.get("/", include_in_schema=False)
def index():
    return FileResponse(BASE / "index.html")


@app.get("/health", include_in_schema=False)
def health():
    return {"ok": True}


# ---------- авторизація ----------
@app.get("/api/config")
def config():
    return {"allow_registration": ALLOW_REGISTRATION}


@app.post("/api/register", status_code=201)
def register(body: Credentials, request: Request, response: Response):
    if not ALLOW_REGISTRATION:
        raise HTTPException(403, "Реєстрацію вимкнено адміністратором")
    if reg_limiter.hit(f"reg|{client_ip(request)}") > 10:
        raise HTTPException(429, "Забагато спроб реєстрації, спробуйте пізніше")
    username = body.username.strip()
    try:
        validate_username(username)
        validate_password(body.password)
    except ValueError as e:
        raise HTTPException(400, str(e))
    pw_hash = hash_password(body.password)
    try:
        with db(write=True) as conn:
            uid = conn.execute(
                "INSERT INTO users(username,password_hash,created_at) VALUES(?,?,?)",
                (username, pw_hash, storage.now())).lastrowid
            storage.create_default_columns(conn, uid)
            token = create_session(conn, uid)
    except sqlite3.IntegrityError:
        raise HTTPException(409, "Це ім'я користувача вже зайняте")
    set_cookie(request, response, token)
    return {"username": username}


@app.post("/api/login")
def login(body: Credentials, request: Request, response: Response):
    ip, username = client_ip(request), body.username.strip()
    k_user, k_ip = f"{ip}|{username.lower()}", f"ip|{ip}"
    if login_limiter.count(k_user) >= 5 or login_limiter.count(k_ip) >= 30:
        raise HTTPException(429, "Забагато невдалих спроб. Зачекайте кілька хвилин")
    with db() as conn:
        row = conn.execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()
    ok = verify_password(body.password, row["password_hash"] if row else DUMMY_HASH)
    if not (row and ok):
        login_limiter.hit(k_user)
        login_limiter.hit(k_ip)
        raise HTTPException(401, "Невірний логін або пароль")
    login_limiter.reset(k_user)
    with db(write=True) as conn:
        token = create_session(conn, row["id"])
    set_cookie(request, response, token)
    return {"username": row["username"]}


@app.post("/api/logout")
def logout(request: Request, response: Response):
    token = request.cookies.get(COOKIE)
    if token:
        with db(write=True) as conn:
            delete_session(conn, token)
    response.delete_cookie(COOKIE, path="/")
    return {"ok": True}


@app.get("/api/me")
def me(user=Depends(current_user)):
    return {"username": user["username"]}


@app.post("/api/password")
def change_password(body: PasswordChange, request: Request, response: Response, user=Depends(current_user)):
    key = f"pw|{user['id']}"
    if login_limiter.count(key) >= 5:
        raise HTTPException(429, "Забагато невдалих спроб. Зачекайте кілька хвилин")
    with db() as conn:
        row = conn.execute("SELECT password_hash FROM users WHERE id=?", (user["id"],)).fetchone()
    if not verify_password(body.old_password, row["password_hash"]):
        login_limiter.hit(key)
        raise HTTPException(400, "Поточний пароль невірний")
    try:
        validate_password(body.new_password)
    except ValueError as e:
        raise HTTPException(400, str(e))
    new_hash = hash_password(body.new_password)
    with db(write=True) as conn:
        conn.execute("UPDATE users SET password_hash=? WHERE id=?", (new_hash, user["id"]))
        conn.execute("DELETE FROM sessions WHERE user_id=?", (user["id"],))  # вихід з усіх пристроїв
        token = create_session(conn, user["id"])
    set_cookie(request, response, token)
    return {"ok": True}


# ---------- дошка ----------
@app.get("/api/board")
def get_board(user=Depends(current_user)):
    return call(storage.board, user["id"])


@app.post("/api/tasks", status_code=201)
def create_task(body: TaskIn, user=Depends(current_user)):
    return call(storage.add_task, user["id"], write=True, **body.model_dump())


@app.patch("/api/tasks/{task_id}")
def update_task(task_id: str, body: TaskPatch, user=Depends(current_user)):
    return call(storage.update_task, user["id"], task_id, body.model_dump(exclude_unset=True), write=True)


@app.delete("/api/tasks/{task_id}", status_code=204)
def delete_task(task_id: str, user=Depends(current_user)):
    call(storage.delete_task, user["id"], task_id, write=True)


@app.post("/api/columns", status_code=201)
def create_column(body: ColumnIn, user=Depends(current_user)):
    return call(storage.add_column, user["id"], body.title, body.position, body.wip_limit, write=True)


@app.patch("/api/columns/{column_id}")
def update_column(column_id: str, body: ColumnPatch, user=Depends(current_user)):
    return call(storage.update_column, user["id"], column_id, body.model_dump(exclude_unset=True), write=True)


@app.delete("/api/columns/{column_id}", status_code=204)
def delete_column(column_id: str, user=Depends(current_user)):
    call(storage.delete_column, user["id"], column_id, write=True)


# ---------- .txt ----------
@app.get("/api/export")
def export_txt(user=Depends(current_user)):
    text = call(storage.export_txt, user["id"])
    return Response(text, media_type="text/plain; charset=utf-8",
                    headers={"Content-Disposition": 'attachment; filename="tasks.txt"'})


@app.post("/api/import")
async def import_txt(request: Request, user=Depends(current_user)):
    if int(request.headers.get("content-length") or 0) > MAX_IMPORT_BYTES:
        raise HTTPException(413, "Файл завеликий (максимум 5 МБ)")
    raw = await request.body()
    if len(raw) > MAX_IMPORT_BYTES:
        raise HTTPException(413, "Файл завеликий (максимум 5 МБ)")
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise HTTPException(400, "Файл має бути у кодуванні UTF-8")
    return await run_in_threadpool(call, storage.import_txt, user["id"], text, write=True)
