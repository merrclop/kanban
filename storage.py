"""Сховище у текстовому файлі: по одному JSON-запису на рядок.

{"type": "column", "id": "todo", "title": "To Do", "position": 1, "wip_limit": null}
{"type": "task", "id": "a1b2c3d4", "title": "...", "column": "todo", ...}

Запис атомарний: пишемо у тимчасовий файл у тій самій теці, fsync, потім os.replace.
"""
from __future__ import annotations

import json
import logging
import os
import re
import tempfile
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path

log = logging.getLogger("storage")

DEFAULT_COLUMNS = [
    {"id": "todo", "title": "To Do"},
    {"id": "in_progress", "title": "In Progress"},
    {"id": "done", "title": "Done"},
]
BASE_IDS = {c["id"] for c in DEFAULT_COLUMNS}
PRIORITIES = {"low", "medium", "high"}


class WipLimitError(Exception):
    """Колонка вже заповнена до WIP-ліміту."""


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def slugify(text: str) -> str:
    return re.sub(r"\W+", "_", text.strip().lower()).strip("_")


class TaskStorage:
    def __init__(self, path: str | os.PathLike):
        self.path = Path(path)
        self._lock = threading.RLock()
        self.columns: list[dict] = []
        self.tasks: list[dict] = []
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.load()

    # ---------- файл ----------
    def load(self) -> None:
        with self._lock:
            columns, tasks = [], []
            if self.path.exists():
                with self.path.open(encoding="utf-8") as f:
                    for n, line in enumerate(f, 1):
                        line = line.strip()
                        if not line:
                            continue
                        try:
                            rec = json.loads(line)
                        except json.JSONDecodeError:
                            log.warning("Пропущено пошкоджений рядок %d у %s", n, self.path)
                            continue
                        kind = rec.pop("type", None) if isinstance(rec, dict) else None
                        if kind == "column" and rec.get("id") and rec.get("title"):
                            columns.append(rec)
                        elif kind == "task":
                            tasks.append(rec)
            if not columns:
                columns = [dict(c) for c in DEFAULT_COLUMNS]
            columns.sort(key=lambda c: c.get("position", 10**9))
            for c in columns:
                c["id"], c["title"] = str(c["id"]), str(c["title"])
                c["wip_limit"] = c.get("wip_limit") or None
            self.columns = columns
            self._renumber()
            first = self.columns[0]["id"]
            ids = {c["id"] for c in self.columns}
            self.tasks = [self._norm_task(t, first, ids) for t in tasks]
            if not self.path.exists():
                self._write()

    @staticmethod
    def _norm_task(rec: dict, first_col: str, col_ids: set) -> dict:
        ts = now()
        return {
            "id": str(rec.get("id") or uuid.uuid4().hex[:8]),
            "title": str(rec.get("title", "")).strip() or "(без назви)",
            "description": str(rec.get("description", "")),
            "priority": rec.get("priority") if rec.get("priority") in PRIORITIES else "medium",
            "tag": str(rec.get("tag", "")),
            "column": rec.get("column") if rec.get("column") in col_ids else first_col,
            "created_at": rec.get("created_at") or ts,
            "updated_at": rec.get("updated_at") or ts,
        }

    def _serialize(self) -> str:
        lines = [json.dumps({"type": "column", **c}, ensure_ascii=False) for c in self.columns]
        lines += [json.dumps({"type": "task", **t}, ensure_ascii=False) for t in self.tasks]
        return "\n".join(lines) + "\n"

    def _write(self) -> None:
        data = self._serialize()
        fd, tmp = tempfile.mkstemp(dir=self.path.parent, prefix=".tasks-", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(data)
                f.flush()
                os.fsync(f.fileno())
            os.chmod(tmp, 0o644)
            os.replace(tmp, self.path)  # атомарна заміна
        except BaseException:
            try:
                os.unlink(tmp)
            except FileNotFoundError:
                pass
            raise

    def save_now(self) -> dict:
        """Ручний запис + перевірка, що файл на диску збігається з пам'яттю."""
        with self._lock:
            self._write()
            return self.status()

    def status(self) -> dict:
        with self._lock:
            exists = self.path.exists()
            info = {"path": str(self.path), "exists": exists, "in_sync": False,
                    "size": 0, "lines": 0, "modified": None,
                    "columns": len(self.columns), "tasks": len(self.tasks)}
            if exists:
                st = self.path.stat()
                disk = self.path.read_text(encoding="utf-8")
                info.update(
                    size=st.st_size,
                    lines=len([l for l in disk.splitlines() if l.strip()]),
                    modified=datetime.fromtimestamp(st.st_mtime, timezone.utc).isoformat(timespec="seconds"),
                    in_sync=(disk == self._serialize()),
                )
            return info

    # ---------- допоміжне ----------
    def _renumber(self) -> None:
        for i, c in enumerate(self.columns, 1):
            c["position"] = i

    def _col(self, col_id: str) -> dict:
        for c in self.columns:
            if c["id"] == col_id:
                return c
        raise LookupError(f"Колонку '{col_id}' не знайдено")

    def _task(self, task_id: str) -> dict:
        for t in self.tasks:
            if t["id"] == task_id:
                return t
        raise LookupError(f"Завдання '{task_id}' не знайдено")

    def _check_wip(self, col_id: str, exclude: str | None = None) -> None:
        col = self._col(col_id)
        limit = col.get("wip_limit")
        if limit:
            count = sum(1 for t in self.tasks if t["column"] == col_id and t["id"] != exclude)
            if count >= limit:
                raise WipLimitError(f"Колонка «{col['title']}» заповнена (WIP-ліміт {limit})")

    # ---------- колонки ----------
    def board(self) -> dict:
        with self._lock:
            return {"columns": [
                {**c, "tasks": [dict(t) for t in self.tasks if t["column"] == c["id"]]}
                for c in self.columns
            ]}

    def add_column(self, title: str, position: int | None = None, wip_limit: int | None = None) -> dict:
        title = title.strip()
        if not title:
            raise ValueError("Назва колонки не може бути порожньою")
        with self._lock:
            if any(c["title"].lower() == title.lower() for c in self.columns):
                raise ValueError("Колонка з такою назвою вже існує")
            ids = {c["id"] for c in self.columns}
            base = slugify(title) or "column"
            cid, i = base, 2
            while cid in ids:
                cid, i = f"{base}_{i}", i + 1
            col = {"id": cid, "title": title, "position": 0, "wip_limit": wip_limit or None}
            idx = len(self.columns) if position is None else max(0, min(position - 1, len(self.columns)))
            self.columns.insert(idx, col)
            self._renumber()
            self._write()
            return dict(col)

    def delete_column(self, col_id: str) -> None:
        with self._lock:
            col = self._col(col_id)
            if col_id in BASE_IDS:
                raise ValueError("Базові колонки видаляти не можна")
            if any(t["column"] == col_id for t in self.tasks):
                raise ValueError("Спочатку перемістіть або видаліть картки з цієї колонки")
            self.columns.remove(col)
            self._renumber()
            self._write()

    # ---------- завдання ----------
    def add_task(self, title, description="", priority="medium", tag="", column="todo") -> dict:
        title = title.strip()
        if not title:
            raise ValueError("Назва завдання не може бути порожньою")
        if priority not in PRIORITIES:
            raise ValueError("Некоректний пріоритет")
        with self._lock:
            self._col(column)
            self._check_wip(column)
            ts = now()
            task = {"id": uuid.uuid4().hex[:8], "title": title, "description": description,
                    "priority": priority, "tag": tag.strip(), "column": column,
                    "created_at": ts, "updated_at": ts}
            self.tasks.append(task)
            self._write()
            return dict(task)

    def update_task(self, task_id: str, changes: dict) -> dict:
        with self._lock:
            old = self._task(task_id)
            idx = self.tasks.index(old)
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
            moved = bool(target) and target != old["column"]
            if moved:
                self._col(target)
                self._check_wip(target, exclude=task_id)
                new["column"] = target
            new["updated_at"] = now()
            self.tasks.pop(idx)
            if moved:
                self.tasks.append(new)        # у кінець нової колонки
            else:
                self.tasks.insert(idx, new)   # позиція не змінюється
            self._write()
            return dict(new)

    def delete_task(self, task_id: str) -> None:
        with self._lock:
            self.tasks.remove(self._task(task_id))
            self._write()
