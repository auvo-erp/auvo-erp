"""REST-API Aufgaben: /api/aufgaben/…"""

import uuid
from datetime import date, datetime, time
from typing import Annotated, Literal, Self

from auvo_erp import core_api
from fastapi import APIRouter, HTTPException, Query, Response, status
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import func, select

from . import refs, service
from .models import Task
from .search import matches

READ = [core_api.require("aufgaben.read")]
WRITE = [core_api.require("aufgaben.write")]

router = APIRouter(tags=["Aufgaben"])

Repeat = Literal["daily", "weekly", "monthly", "yearly"]
Due = Annotated[date, Field(ge=date(2000, 1, 1), le=date(2100, 12, 31))]


class TaskIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    title: Annotated[str, Field(min_length=1, max_length=200)]
    note: Annotated[str, Field(max_length=5000)] | None = None
    due: Due | None = None
    due_time: time | None = None
    important: bool = False
    repeat: Repeat | None = None
    party_id: uuid.UUID | None = None

    @model_validator(mode="after")
    def _due_needed(self) -> Self:
        if self.due is None and self.repeat:
            raise ValueError("Eine Wiederholung braucht ein Datum")
        if self.due is None and self.due_time:
            raise ValueError("Eine Uhrzeit braucht ein Datum")
        return self


class TaskCreate(TaskIn):
    # Beleg oder Mail, zu der die Aufgabe gehört; danach fest
    ref_type: str | None = None
    ref_id: uuid.UUID | None = None


class MoveIn(BaseModel):
    due: Due


class TaskOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    title: str
    note: str | None
    due: date | None
    due_time: time | None
    important: bool
    repeat: Repeat | None
    party_id: uuid.UUID | None
    party_name: str | None = None
    ref_type: str | None
    ref_id: uuid.UUID | None
    ref_label: str | None
    ref_path: str | None = None
    followup: bool
    done_at: datetime | None
    done_reason: str | None
    created_at: datetime


class TasksOut(BaseModel):
    today: date
    total: int
    tasks: list[TaskOut]


async def _outs(session, auth, rows: list[Task]) -> list[TaskOut]:
    names = await core_api.party_names(session, [t.party_id for t in rows])
    out = []
    for t in rows:
        label, path = t.ref_label, refs.path(t.ref_type, t.ref_id)
        if t.ref_type and t.ref_id and label and label.endswith(refs.DRAFT):
            # beim Anlegen war es ein Entwurf: heutige Nummer zeigen, ohne Link, wenn gelöscht
            info = await refs.lookup(session, auth, t.ref_type, t.ref_id)
            label, path = (info.label, path) if info else (label, None)
        out.append(
            TaskOut.model_validate(t).model_copy(
                update={"party_name": names.get(t.party_id), "ref_label": label, "ref_path": path}
            )
        )
    return out


async def _out(session, auth, task: Task) -> TaskOut:
    await session.commit()
    await session.refresh(task)
    return (await _outs(session, auth, [task]))[0]


async def _get(session, task_id: uuid.UUID) -> Task:
    task = await service.locked(session, task_id)
    if task is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Aufgabe nicht gefunden")
    return task


def _set_rhythm(task: Task, data: TaskIn) -> None:
    """Die Wiederholung zählt ab dem eingegebenen Datum."""
    task.planned = data.due if data.repeat else None
    task.repeat_day = data.due.day if data.repeat and data.due else None


async def _check_party(session, party_id: uuid.UUID | None) -> None:
    if party_id is not None and await core_api.get_party(session, party_id) is None:
        core_api.raise_errors([(("body", "party_id"), "Kunde nicht gefunden")])


@router.get("/tasks", response_model=TasksOut, dependencies=READ)
async def list_tasks(
    session: core_api.Session,
    auth: core_api.Auth,
    view: Literal["open", "due", "done"] = "open",
    q: str = "",
    party_id: uuid.UUID | None = None,
    ref_type: str | None = None,
    ref_id: uuid.UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> TasksOut:
    """Offene Aufgaben nach Fälligkeit (`due`: nur bis heute) oder erledigte, neueste zuerst."""
    today = service.today()
    conditions = [Task.done_at.is_not(None) if view == "done" else Task.done_at.is_(None)]
    if view == "due":
        conditions.append(Task.due <= today)
    if q.strip():
        conditions.append(matches(q))
    if party_id is not None:
        conditions.append(Task.party_id == party_id)
    if ref_id is not None:
        conditions += [Task.ref_type == ref_type, Task.ref_id == ref_id]
    order = (
        [Task.done_at.desc(), Task.id]
        if view == "done"
        else [
            Task.due.asc().nulls_last(),
            Task.important.desc(),
            Task.due_time.asc().nulls_last(),
            Task.created_at,
            Task.id,
        ]
    )
    total = await session.scalar(select(func.count()).select_from(Task).where(*conditions))
    rows = await session.scalars(
        select(Task).where(*conditions).order_by(*order).limit(limit).offset(offset)
    )
    return TasksOut(today=today, total=total, tasks=await _outs(session, auth, list(rows)))


@router.get("/tasks/{task_id}", response_model=TaskOut, dependencies=READ)
async def get_task(task_id: uuid.UUID, session: core_api.Session, auth: core_api.Auth) -> TaskOut:
    task = await session.get(Task, task_id)
    if task is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Aufgabe nicht gefunden")
    return (await _outs(session, auth, [task]))[0]


@router.post("/tasks", response_model=TaskOut, status_code=201, dependencies=WRITE)
async def create_task(data: TaskCreate, session: core_api.Session, auth: core_api.Auth) -> TaskOut:
    await _check_party(session, data.party_id)
    task = Task(**data.model_dump(), created_by=auth.user_id)
    _set_rhythm(task, data)
    if (data.ref_type is None) != (data.ref_id is None):
        core_api.raise_errors([(("body", "ref_id"), "Bezug unvollständig")])
    if data.ref_type and data.ref_id:
        info = await refs.lookup(session, auth, data.ref_type, data.ref_id)
        if info is None:
            core_api.raise_errors([(("body", "ref_id"), "Beleg oder Mail nicht gefunden")])
        task.ref_label = info.label
        task.party_id = data.party_id or info.party_id
    session.add(task)
    return await _out(session, auth, task)


@router.put("/tasks/{task_id}", response_model=TaskOut, dependencies=WRITE)
async def update_task(
    task_id: uuid.UUID, data: TaskIn, session: core_api.Session, auth: core_api.Auth
) -> TaskOut:
    task = await _get(session, task_id)
    await _check_party(session, data.party_id)
    if data.due != task.due or data.repeat != task.repeat:
        _set_rhythm(task, data)
    for name, value in data.model_dump().items():
        setattr(task, name, value)
    return await _out(session, auth, task)


@router.post("/tasks/{task_id}/move", response_model=TaskOut, dependencies=WRITE)
async def move_task(
    task_id: uuid.UUID, data: MoveIn, session: core_api.Session, auth: core_api.Auth
) -> TaskOut:
    """Verschieben; der Rhythmus einer wiederkehrenden Aufgabe bleibt, wie er war."""
    task = await _get(session, task_id)
    if task.done_at is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Die Aufgabe ist schon erledigt")
    task.due = data.due
    return await _out(session, auth, task)


@router.post("/tasks/{task_id}/done", response_model=TaskOut, dependencies=WRITE)
async def finish_task(
    task_id: uuid.UUID, session: core_api.Session, auth: core_api.Auth
) -> TaskOut:
    task = await _get(session, task_id)
    await service.finish(session, task)
    return await _out(session, auth, task)


@router.post("/tasks/{task_id}/reopen", response_model=TaskOut, dependencies=WRITE)
async def reopen_task(
    task_id: uuid.UUID, session: core_api.Session, auth: core_api.Auth
) -> TaskOut:
    task = await _get(session, task_id)
    try:
        await service.reopen(session, task)
    except service.TaskError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    return await _out(session, auth, task)


@router.delete("/tasks/{task_id}", status_code=204, dependencies=WRITE)
async def delete_task(task_id: uuid.UUID, session: core_api.Session) -> Response:
    await session.delete(await _get(session, task_id))
    await session.commit()
    return Response(status_code=204)
