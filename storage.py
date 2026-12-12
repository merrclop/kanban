"""Операції з дошкою в SQLite. Кожна функція працює лише з даними одного user_id.

Експорт/імпорт у .txt: по одному JSON-запису на рядок, формат такий самий,
як у попередній версії (type = column | task).
"""
from __future__ import annotations

import json
import re
import uuid
from datetime import datetime, timezone

PRIORITIES = {"low", "medium", "high"}
DEFAULT_COLUMNS = [("todo", "To Do"), ("in_progress", "In Progress"), ("done", "Done")]
BASE_SLUGS = {s for s, _ in DEFAULT_COLUMNS}
MAX_IMPORT_TASKS = 5000


class WipLimitError(Exception):
    """Колонка вже заповнена до WIP-ліміту."""


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def slugify(text: str) -> str:
    return re.sub(r"\W+", "_", text.strip().lower()).strip("_")


# ---------- допоміжне ----------
def create_default_columns(conn, uid: int) -> None:
    for i, (slug, title) in enumerate(DEFAULT_COLUMNS, 1):
        conn.execute("INSERT INTO columns(user_id,slug,title,position) VALUES(?,?,?,?)",
                     (uid, slug, title, i))


def _col(conn, uid: int, slug: str):
    row = conn.execute("SELECT * FROM columns WHERE user_id=? AND slug=?", (uid, slug)).fetchone()
    if not row:
        raise LookupError(f"Колонку '{slug}' не знайдено")
    return row


def _next_pos(conn, uid: int) -> int:
    return conn.execute("SELECT COALESCE(MAX(position),0)+1 FROM tasks WHERE user_id=?", (uid,)).fetchone()[0]


def _check_wip(conn, uid: int, col, exclude: str = "") -> None:
    limit = col["wip_limit"]
    if limit:
        n = conn.execute("SELECT COUNT(*) FROM tasks WHERE user_id=? AND column_id=? AND id<>?",
                         (uid, col["id"], exclude)).fetchone()[0]
        if n >= limit:
            raise WipLimitError(f"Колонка «{col['title']}» заповнена (WIP-ліміт {limit})")


def _task_dict(r, slug: str) -> dict:
    return {"id": r["id"], "title": r["title"], "description": r["description"],
            "priority": r["priority"], "tag": r["tag"], "column": slug,
            "created_at": r["created_at"], "updated_at": r["updated_at"]}


def _get_task(conn, uid: int, tid: str) -> dict:
    r = conn.execute(
        "SELECT t.*, c.slug AS col_slug FROM tasks t JOIN columns c ON c.id = t.column_id "
        "WHERE t.id=? AND t.user_id=?", (tid, uid)).fetchone()
    if not r:
        raise LookupError(f"Завдання '{tid}' не знайдено")
    return _task_dict(r, r["col_slug"])


def _renumber_columns(conn, uid: int) -> None:
    ids = [r["id"] for r in conn.execute(
        "SELECT id FROM columns WHERE user_id=? ORDER BY position, id", (uid,))]
    for i, cid in enumerate(ids, 1):
        conn.execute("UPDATE columns SET position=? WHERE id=?", (i, cid))


def _place_task(conn, uid: int, column_id: int, tid: str, position: int | None = None) -> None:
    ids = [r["id"] for r in conn.execute(
        "SELECT id FROM tasks WHERE user_id=? AND column_id=? AND id<>? ORDER BY position, created_at, id",
        (uid, column_id, tid))]
    idx = len(ids) if position is None else max(0, min(position - 1, len(ids)))
    ids.insert(idx, tid)
    for i, task_id in enumerate(ids, 1):
        conn.execute("UPDATE tasks SET column_id=?, position=? WHERE id=? AND user_id=?",
                     (column_id, i, task_id, uid))


def _renumber_tasks(conn, uid: int, column_id: int) -> None:
    ids = [r["id"] for r in conn.execute(
        "SELECT id FROM tasks WHERE user_id=? AND column_id=? ORDER BY position, created_at, id",
        (uid, column_id))]
    for i, task_id in enumerate(ids, 1):
        conn.execute("UPDATE tasks SET position=? WHERE id=? AND user_id=?", (i, task_id, uid))


# ---------- дошка та колонки ----------
def board(conn, uid: int) -> dict:
    cols = conn.execute("SELECT * FROM columns WHERE user_id=? ORDER BY position, id", (uid,)).fetchall()
    out = {c["id"]: {"id": c["slug"], "title": c["title"], "position": c["position"],
                     "wip_limit": c["wip_limit"], "tasks": []} for c in cols}
    for t in conn.execute("SELECT * FROM tasks WHERE user_id=? ORDER BY position, created_at, id", (uid,)):
        col = out.get(t["column_id"])
        if col:
            col["tasks"].append(_task_dict(t, col["id"]))
    return {"columns": list(out.values())}


def add_column(conn, uid: int, title: str, position: int | None = None, wip_limit: int | None = None) -> dict:
    title = title.strip()
    if not title:
        raise ValueError("Назва колонки не може бути порожньою")
    rows = conn.execute("SELECT slug, title FROM columns WHERE user_id=?", (uid,)).fetchall()
    if any(r["title"].lower() == title.lower() for r in rows):
        raise ValueError("Колонка з такою назвою вже існує")
    slugs = {r["slug"] for r in rows}
    base = slugify(title) or "column"
    slug, i = base, 2
    while slug in slugs:
        slug, i = f"{base}_{i}", i + 1
    pos = len(rows) + 1 if position is None else max(1, min(position, len(rows) + 1))
    conn.execute("UPDATE columns SET position=position+1 WHERE user_id=? AND position>=?", (uid, pos))
    conn.execute("INSERT INTO columns(user_id,slug,title,position,wip_limit) VALUES(?,?,?,?,?)",
                 (uid, slug, title, pos, wip_limit or None))
    return {"id": slug, "title": title, "position": pos, "wip_limit": wip_limit or None}


def update_column(conn, uid: int, slug: str, changes: dict) -> dict:
    col = _col(conn, uid, slug)
    title = col["title"]
    if "title" in changes and changes["title"] is not None:
        title = changes["title"].strip()
        if not title:
            raise ValueError("Назва колонки не може бути порожньою")
        dup = conn.execute(
            "SELECT 1 FROM columns WHERE user_id=? AND id<>? AND lower(title)=lower(?)",
            (uid, col["id"], title)).fetchone()
        if dup:
            raise ValueError("Колонка з такою назвою вже існує")
    wip_limit = col["wip_limit"]
    if "wip_limit" in changes:
        val = changes["wip_limit"]
        wip_limit = val if (isinstance(val, int) and val > 0) else None
    conn.execute("UPDATE columns SET title=?, wip_limit=? WHERE id=?", (title, wip_limit, col["id"]))
    if "position" in changes and changes["position"] is not None:
        ids = [r["id"] for r in conn.execute(
            "SELECT id FROM columns WHERE user_id=? AND id<>? ORDER BY position, id", (uid, col["id"]))]
        idx = max(0, min(changes["position"] - 1, len(ids)))
        ids.insert(idx, col["id"])
        for i, cid in enumerate(ids, 1):
            conn.execute("UPDATE columns SET position=? WHERE id=?", (i, cid))
    row = conn.execute("SELECT * FROM columns WHERE id=?", (col["id"],)).fetchone()
    return {"id": row["slug"], "title": row["title"], "position": row["position"], "wip_limit": row["wip_limit"]}


def delete_column(conn, uid: int, slug: str) -> None:
    col = _col(conn, uid, slug)
    if slug in BASE_SLUGS:
        raise ValueError("Базові колонки видаляти не можна")
    if conn.execute("SELECT 1 FROM tasks WHERE column_id=?", (col["id"],)).fetchone():
        raise ValueError("Спочатку перемістіть або видаліть картки з цієї колонки")
    conn.execute("DELETE FROM columns WHERE id=?", (col["id"],))
    _renumber_columns(conn, uid)


# ---------- завдання ----------
def add_task(conn, uid: int, title: str, description: str = "", priority: str = "medium",
             tag: str = "", column: str = "todo") -> dict:
    title = title.strip()
    if not title:
        raise ValueError("Назва завдання не може бути порожньою")
    if priority not in PRIORITIES:
        raise ValueError("Некоректний пріоритет")
    col = _col(conn, uid, column)
    _check_wip(conn, uid, col)
    tid, ts = uuid.uuid4().hex[:12], now()
    conn.execute(
        "INSERT INTO tasks(id,user_id,column_id,title,description,priority,tag,position,created_at,updated_at) "
        "VALUES(?,?,?,?,?,?,?,?,?,?)",
        (tid, uid, col["id"], title, description, priority, tag.strip(), _next_pos(conn, uid), ts, ts))
    return _get_task(conn, uid, tid)


def update_task(conn, uid: int, tid: str, changes: dict) -> dict:
    old = _get_task(conn, uid, tid)
    new = dict(old)
    for k in ("title", "description", "priority", "tag"):
        v = changes.get(k)
        if v is not None:
            new[k] = v.strip() if k in ("title", "tag") else v
    if not new["title"]:
        raise ValueError("Назва завдання не може бути порожньою")
    if new["priority"] not in PRIORITIES:
        raise ValueError("Некоректний пріоритет")
    target = changes.get("column")
    pos = changes.get("position")
    moved = bool(target) and target != old["column"]
    if moved:
        old_col = _col(conn, uid, old["column"])
        col = _col(conn, uid, target)
        _check_wip(conn, uid, col, exclude=tid)
        _place_task(conn, uid, col["id"], tid, pos)
        _renumber_tasks(conn, uid, old_col["id"])
    elif pos is not None:
        col = _col(conn, uid, old["column"])
        _place_task(conn, uid, col["id"], tid, pos)
    conn.execute(
        "UPDATE tasks SET title=?, description=?, priority=?, tag=?, updated_at=? WHERE id=? AND user_id=?",
        (new["title"], new["description"], new["priority"], new["tag"], now(), tid, uid))
    return _get_task(conn, uid, tid)


def delete_task(conn, uid: int, tid: str) -> None:
    if conn.execute("DELETE FROM tasks WHERE id=? AND user_id=?", (tid, uid)).rowcount == 0:
        raise LookupError(f"Завдання '{tid}' не знайдено")


# ---------- .txt: експорт / імпорт ----------
def export_txt(conn, uid: int) -> str:
    b = board(conn, uid)
    lines = []
    for c in b["columns"]:
        lines.append(json.dumps({"type": "column", "id": c["id"], "title": c["title"],
                                 "position": c["position"], "wip_limit": c["wip_limit"]},
                                ensure_ascii=False))
    for c in b["columns"]:
        for t in c["tasks"]:
            lines.append(json.dumps({"type": "task", **t}, ensure_ascii=False))
    return "\n".join(lines) + "\n"


def import_txt(conn, uid: int, text: str) -> dict:
    cols_rec, tasks_rec, bad = [], [], 0
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            rec = json.loads(line)
        except json.JSONDecodeError:
            bad += 1
            continue
        kind = rec.get("type") if isinstance(rec, dict) else None
        if kind == "column":
            cols_rec.append(rec)
        elif kind == "task":
            tasks_rec.append(rec)
        else:
            bad += 1
    if len(tasks_rec) > MAX_IMPORT_TASKS:
        raise ValueError(f"Забагато завдань для імпорту (максимум {MAX_IMPORT_TASKS})")

    existing = {r["slug"] for r in conn.execute("SELECT slug FROM columns WHERE user_id=?", (uid,))}
    by_title = {r["title"].lower(): r["slug"] for r in conn.execute(
        "SELECT slug, title FROM columns WHERE user_id=?", (uid,))}
    slug_map, cols_added = {}, 0
    cols_rec.sort(key=lambda r: r["position"] if isinstance(r.get("position"), int) else 10**9)
    for rec in cols_rec:
        slug = str(rec.get("id") or "").strip()
        title = str(rec.get("title") or "").strip()[:60]
        if not slug or not title:
            bad += 1
            continue
        if slug in existing:
            slug_map[slug] = slug
        elif title.lower() in by_title:
            slug_map[slug] = by_title[title.lower()]
        else:
            wip = rec.get("wip_limit")
            created = add_column(conn, uid, title, None, wip if isinstance(wip, int) and wip > 0 else None)
            slug_map[slug] = created["id"]
            existing.add(created["id"])
            by_title[title.lower()] = created["id"]
            cols_added += 1

    first = conn.execute("SELECT slug FROM columns WHERE user_id=? ORDER BY position LIMIT 1", (uid,)).fetchone()[0]
    tasks_added = skipped = 0
    for rec in tasks_rec:
        title = str(rec.get("title") or "").strip()[:200]
        if not title:
            bad += 1
            continue
        description = str(rec.get("description") or "")[:5000]
        created = str(rec.get("created_at") or "")
        if created and conn.execute(
                "SELECT 1 FROM tasks WHERE user_id=? AND title=? AND description=? AND created_at=?",
                (uid, title, description, created)).fetchone():
            skipped += 1              # повторний імпорт того ж файлу не дублює картки
            continue
        tid = str(rec.get("id") or "")
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,32}", tid) or \
                conn.execute("SELECT 1 FROM tasks WHERE id=?", (tid,)).fetchone():
            tid = uuid.uuid4().hex[:12]   # id зайнятий (напр. чужою карткою) — видаємо новий
        raw_col = rec.get("column")
        slug = slug_map.get(raw_col) or (raw_col if raw_col in existing else first)
        col = _col(conn, uid, slug)
        prio = rec.get("priority") if rec.get("priority") in PRIORITIES else "medium"
        ts = now()
        conn.execute(
            "INSERT INTO tasks(id,user_id,column_id,title,description,priority,tag,position,created_at,updated_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?)",
            (tid, uid, col["id"], title, description, prio,
             str(rec.get("tag") or "").strip()[:50], _next_pos(conn, uid),
             created or ts, ts))
        tasks_added += 1
    return {"columns_added": cols_added, "tasks_added": tasks_added, "skipped": skipped, "bad_lines": bad}
