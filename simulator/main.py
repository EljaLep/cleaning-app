import json
import os
import random
import threading
import time
from collections import deque
from datetime import datetime, timedelta, timezone
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from uuid import uuid4
from zoneinfo import ZoneInfo

from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field


MAIN_API_URL = os.environ.get("MAIN_API_URL", "http://app:8000").rstrip("/")
HELSINKI = ZoneInfo("Europe/Helsinki")
NAMES = (
    ("Aino", "Simulaatio"),
    ("Mika", "Testinen"),
    ("Ella", "Esimerkki"),
    ("Noora", "Mallikas"),
    ("Eero", "Kokeilu"),
    ("Saara", "Harjoitus"),
    ("Oskari", "Kuvitteellinen"),
    ("Veera", "Demohenkilö"),
)
ADDRESSES = (
    "Urho Kekkosen katu 1, Helsinki",
    "Itäkatu 1-7, Helsinki",
    "Leppävaarankatu 3-9, Espoo",
    "Länsituuli 5, Espoo",
    "Ratatie 11, Vantaa",
    "Vantaanportinkatu 3, Vantaa",
)
SERVICES = ("Standard clean", "Deep clean", "Move in / move out")
SIZES = ("Studio / 1 bedroom", "2 bedrooms", "3 bedrooms", "4+ bedrooms")

lock = threading.Lock()
stop_worker = threading.Event()
events = deque(maxlen=100)
attempted_completions = set()
reported_issue_tasks = set()
generated_requests = 0
completion_attempts = 0
actors_running = False
last_request_at = None
cleaner_tokens = {}
try:
    CLEANER_CREDENTIALS = json.loads(os.environ.get("SIMULATOR_CLEANER_CREDENTIALS") or "{}")
except json.JSONDecodeError as error:
    raise RuntimeError("SIMULATOR_CLEANER_CREDENTIALS must be a JSON object") from error
if not isinstance(CLEANER_CREDENTIALS, dict) or any(
    not isinstance(email, str) or not isinstance(password, str) or not password
    for email, password in CLEANER_CREDENTIALS.items()
):
    raise RuntimeError("SIMULATOR_CLEANER_CREDENTIALS must map employee emails to passwords")


def main_api(path, method="GET", payload=None, auth_token=None):
    body = None if payload is None else json.dumps(payload).encode()
    headers = {"Content-Type": "application/json"}
    if auth_token:
        headers["Cookie"] = f"kotova_session={auth_token}"
    request = Request(
        f"{MAIN_API_URL}{path}",
        data=body,
        method=method,
        headers=headers,
    )
    try:
        with urlopen(request, timeout=5) as response:
            response_body = response.read()
            return response.status, json.loads(response_body) if response_body else {}
    except HTTPError as error:
        response_body = error.read()
        try:
            result = json.loads(response_body) if response_body else {}
        except json.JSONDecodeError:
            result = {"detail": error.reason}
        return error.code, result
    except URLError as error:
        raise RuntimeError(f"Main app API is unavailable: {error.reason}") from error


def login_cleaner(email, password):
    body = json.dumps({"email": email, "password": password}).encode()
    request = Request(
        f"{MAIN_API_URL}/api/auth/login",
        data=body,
        method="POST",
        headers={"Content-Type": "application/json"},
    )
    try:
        with urlopen(request, timeout=5) as response:
            response_body = response.read()
            cookie = response.headers.get("Set-Cookie", "").split(";", 1)[0]
            token = cookie.partition("=")[2]
            result = json.loads(response_body) if response_body else {}
            return response.status, result, token
    except HTTPError as error:
        response_body = error.read()
        try:
            result = json.loads(response_body) if response_body else {}
        except json.JSONDecodeError:
            result = {"detail": error.reason}
        return error.code, result, ""
    except URLError as error:
        raise RuntimeError(f"Main app API is unavailable: {error.reason}") from error


def simulated_now():
    status, clock = main_api("/api/time")
    if status != 200:
        raise RuntimeError(f"Main app returned HTTP {status} for its simulated clock")
    return datetime.fromisoformat(clock["simulated_at"]).astimezone(HELSINKI)


def add_event(message, kind="info", when=None):
    if when is None:
        try:
            when = simulated_now()
        except RuntimeError:
            when = datetime.now(HELSINKI)
    entry = {
        "at": when.strftime("%Y-%m-%d %H:%M:%S"),
        "kind": kind,
        "message": message,
    }
    with lock:
        events.appendleft(entry)


def generate_requests(count):
    global generated_requests
    clock_now = simulated_now()
    created = []
    for _ in range(count):
        first, last = random.choice(NAMES)
        name = f"{first} {last}"
        email = f"sim-{uuid4().hex[:12]}@example.invalid"
        preferred_date = (clock_now.date() + timedelta(days=random.randint(1, 5))).isoformat()
        payload = {
            "name": name,
            "email": email,
            "address": random.choice(ADDRESSES),
            "size": random.choice(SIZES),
            "service": random.choice(SERVICES),
            "date": preferred_date,
            "notes": "Generated by the Kotova simulator.",
        }
        status, response = main_api("/api/requests", "POST", payload)
        if status != 201:
            add_event(f"Customer request failed ({status}): {response.get('detail', 'unknown error')}", "error", clock_now)
            continue
        with lock:
            generated_requests += 1
        created.append(response)
        add_event(
            f"{name} requested a {payload['service'].lower()} at {payload['address']} for {preferred_date}.",
            "request",
            clock_now,
        )
    return created


def simulate_cleaners(clock_now):
    global completion_attempts
    if not CLEANER_CREDENTIALS:
        return

    start_date = (clock_now.date() - timedelta(days=365)).isoformat()
    end_date = clock_now.date().isoformat()
    for email, password in CLEANER_CREDENTIALS.items():
        token = cleaner_tokens.get(email)
        if token is None:
            login_status, login, token = login_cleaner(email, password)
            if login_status != 200 or not token:
                add_event(f"Cleaner actor sign-in failed for {email} (HTTP {login_status}).", "error", clock_now)
                continue
            cleaner_tokens[email] = token
        status, cleaners = main_api("/api/cleaners", auth_token=token)
        if status == 401:
            cleaner_tokens.pop(email, None)
            continue
        if status != 200 or not cleaners:
            add_event(f"Could not load cleaner calendar for {email} (HTTP {status}).", "error", clock_now)
            continue
        cleaner = cleaners[0]
        query = urlencode({
            "cleaner_id": cleaner["id"],
            "start": start_date,
            "end": end_date,
        })
        status, tasks = main_api(f"/api/tasks?{query}", auth_token=token)
        if status == 401:
            cleaner_tokens.pop(email, None)
            continue
        if status != 200:
            raise RuntimeError(f"Could not list tasks for {cleaner['name']} (HTTP {status})")
        for task in tasks:
            task_id = task["id"]
            scheduled_end = datetime.fromisoformat(task["scheduled_end"])
            key = (cleaner["id"], task_id)
            with lock:
                already_attempted = key in attempted_completions
                if (
                    already_attempted
                    and key in reported_issue_tasks
                    and task["status"] == "IN_PROGRESS"
                    and not task["has_open_completion_report"]
                ):
                    attempted_completions.remove(key)
                    reported_issue_tasks.remove(key)
                    already_attempted = False
            scheduled_start = datetime.fromisoformat(task["scheduled_start"])
            if task["status"] not in ("SCHEDULED", "IN_PROGRESS"):
                continue
            if already_attempted:
                continue
            task_status = task["status"]
            if task_status == "SCHEDULED" and not task.get("cleaner_confirmed_at"):
                confirm_status, confirm_result = main_api(
                    f"/api/tasks/{task_id}/confirm",
                    "POST",
                    auth_token=token,
                )
                if confirm_status == 401:
                    cleaner_tokens.pop(email, None)
                    continue
                if confirm_status != 200:
                    add_event(
                        f"{cleaner['name']} could not confirm task {task_id}: HTTP {confirm_status} "
                        f"({confirm_result.get('detail', 'unknown error')}).",
                        "error",
                        clock_now,
                    )
                    continue
                add_event(f"{cleaner['name']} confirmed task {task_id}.", "task-confirm", clock_now)
            if task_status == "SCHEDULED" and scheduled_start <= clock_now:
                start_status, start_result = main_api(
                    f"/api/tasks/{task_id}/start",
                    "POST",
                    auth_token=token,
                )
                if start_status == 401:
                    cleaner_tokens.pop(email, None)
                    continue
                if start_status != 200:
                    add_event(
                        f"{cleaner['name']} could not start task {task_id}: HTTP {start_status} "
                        f"({start_result.get('detail', 'unknown error')}).",
                        "error",
                        clock_now,
                    )
                    continue
                task_status = "IN_PROGRESS"
                add_event(f"{cleaner['name']} started task {task_id}.", "task-start", clock_now)
            if task_status != "IN_PROGRESS" or scheduled_end > clock_now:
                continue

            outcome = "issue" if random.random() < 0.1 else "completed"
            payload = (
                {"outcome": "issue", "issue": "The requested cleaning supplies were unavailable."}
                if outcome == "issue"
                else {"outcome": "completed"}
            )
            response_status, response = main_api(
                f"/api/tasks/{task_id}/complete",
                "POST",
                payload,
                auth_token=token,
            )
            if response_status == 401:
                cleaner_tokens.pop(email, None)
                continue
            with lock:
                attempted_completions.add(key)
                completion_attempts += 1
            if response_status >= 400:
                add_event(
                    f"{cleaner['name']} could not report completion for task {task_id}: HTTP {response_status} ({response.get('detail', 'unknown error')}).",
                    "error",
                    clock_now,
                )
            elif outcome == "issue":
                with lock:
                    reported_issue_tasks.add(key)
                add_event(
                    f"{cleaner['name']} reported an issue for task {task_id}; management review is required.",
                    "completion-issue",
                    clock_now,
                )
            else:
                add_event(f"{cleaner['name']} completed task {task_id}.", "completion", clock_now)


def worker_loop():
    global last_request_at
    while not stop_worker.wait(1):
        with lock:
            enabled = actors_running
        if not enabled:
            continue
        try:
            now = simulated_now()
            should_generate = False
            with lock:
                if last_request_at is None:
                    last_request_at = now
                elif now - last_request_at >= timedelta(hours=6):
                    should_generate = True
                    last_request_at = now
            if should_generate:
                generate_requests(1)
            simulate_cleaners(now)
        except RuntimeError as error:
            add_event(str(error), "error")


@asynccontextmanager
async def lifespan(_app):
    stop_worker.clear()
    worker = threading.Thread(target=worker_loop, name="simulator-actors", daemon=True)
    worker.start()
    yield
    stop_worker.set()
    worker.join(timeout=3)


app = FastAPI(title="Kotova Simulator", docs_url=None, redoc_url=None, lifespan=lifespan)


class ControlInput(BaseModel):
    simulated_local: datetime
    rate: float = Field(gt=0, le=1000)
    clock_running: bool
    actors_running: bool


class GenerateInput(BaseModel):
    count: int = Field(ge=1, le=50)


def read_state():
    try:
        status, clock = main_api("/api/time")
    except RuntimeError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    if status != 200:
        raise HTTPException(status_code=503, detail="Main app simulated clock is unavailable")
    local_time = datetime.fromisoformat(clock["simulated_at"]).astimezone(HELSINKI)
    with lock:
        return {
            "clock": clock,
            "simulated_local": local_time.strftime("%Y-%m-%dT%H:%M"),
            "app_url": os.environ.get("APP_PUBLIC_URL", "http://localhost:8000"),
            "actors_running": actors_running,
            "cleaner_actors_configured": len(CLEANER_CREDENTIALS),
            "generated_requests": generated_requests,
            "completion_attempts": completion_attempts,
            "events": list(events),
        }


@app.get("/api/health")
def health():
    status, _ = main_api("/api/health")
    if status != 200:
        raise HTTPException(status_code=503, detail="Main app API is unavailable")
    return {"status": "ok"}


@app.get("/api/state")
def state():
    return read_state()


@app.put("/api/control")
def control(data: ControlInput):
    local_time = data.simulated_local
    if local_time.tzinfo is None:
        local_time = local_time.replace(tzinfo=HELSINKI)
    else:
        local_time = local_time.astimezone(HELSINKI)
    try:
        status, result = main_api(
            "/api/time",
            "PUT",
            {
                "simulated_at": local_time.astimezone(timezone.utc).isoformat(),
                "rate": data.rate,
                "running": data.clock_running,
            },
        )
    except RuntimeError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    if status != 200:
        raise HTTPException(status_code=502, detail=f"Could not update shared clock: {result}")

    global actors_running, last_request_at
    with lock:
        actors_running = data.actors_running
        last_request_at = datetime.fromisoformat(result["simulated_at"]).astimezone(HELSINKI)
    add_event(
        f"Shared clock set to {last_request_at.strftime('%Y-%m-%d %H:%M')} Europe/Helsinki at {data.rate}×; "
        f"clock {'running' if data.clock_running else 'paused'}, actors {'enabled' if data.actors_running else 'paused'}.",
        "clock",
        last_request_at,
    )
    return read_state()


@app.post("/api/generate")
def generate(data: GenerateInput):
    try:
        created = generate_requests(data.count)
    except RuntimeError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    return {"created": len(created), "requests": created}


app.mount("/", StaticFiles(directory=os.path.join(os.path.dirname(__file__), "static"), html=True), name="static")
