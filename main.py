import os
from pathlib import Path
from typing import Literal, Optional

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from storage import TaskStorage, WipLimitError

BASE = Path(__file__).parent
storage = TaskStorage(os.getenv("TASKS_FILE", "data/tasks.txt"))
app = FastAPI(title="Kanban + tasks.txt")

Priority = Literal["low", "medium", "high"]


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


class ColumnIn(BaseModel):
    title: str = Field(min_length=1, max_length=60)
    position: Optional[int] = Field(None, ge=1, description="1 = перша; порожньо = в кінець")
    wip_limit: Optional[int] = Field(None, ge=1)


def run(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except LookupError as e:
        raise HTTPException(404, str(e.args[0]))
    except WipLimitError as e:
        raise HTTPException(409, str(e))
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.get("/", include_in_schema=False)
def index():
    return FileResponse(BASE / "index.html")


@app.get("/health", include_in_schema=False)
def health():
    return {"ok": True}


@app.get("/api/board")
def get_board():
    return storage.board()


@app.post("/api/tasks", status_code=201)
def create_task(body: TaskIn):
    return run(storage.add_task, **body.model_dump())


@app.patch("/api/tasks/{task_id}")
def update_task(task_id: str, body: TaskPatch):
    return run(storage.update_task, task_id, body.model_dump(exclude_unset=True))


@app.delete("/api/tasks/{task_id}", status_code=204)
def delete_task(task_id: str):
    run(storage.delete_task, task_id)


@app.post("/api/columns", status_code=201)
def create_column(body: ColumnIn):
    return run(storage.add_column, body.title, body.position, body.wip_limit)


@app.delete("/api/columns/{column_id}", status_code=204)
def delete_column(column_id: str):
    run(storage.delete_column, column_id)


@app.post("/api/save")
def save():
    """Примусовий запис у .txt + перевірка збігу з диском."""
    return storage.save_now()


@app.get("/api/storage/status")
def storage_status():
    return storage.status()
