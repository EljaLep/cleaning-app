import json
import os
import hashlib
import hmac
import secrets
import urllib.parse
import urllib.request
from contextlib import asynccontextmanager
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import Literal
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import psycopg
from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator
from psycopg.rows import dict_row


SESSION_COOKIE = "kotova_session"
SESSION_DURATION = timedelta(hours=12)
PASSWORD_ITERATIONS = 310_000
DEMO_PROFILE_SWITCHING = os.environ.get("DEMO_PROFILE_SWITCHING", "").lower() == "true"

NOMINATIM_USER_AGENT = "KotovaManager/1.0 (https://kotova.example; admin@kotova.example)"
# Address -> (latitude, longitude) or None when the address could not be geocoded.
GEOCODE_CACHE: dict[str, tuple[float, float] | None] = {}


def geocode_address(address: str) -> tuple[float, float] | None:
    """Geocode a single address with OpenStreetMap Nominatim.

    Results are cached for the lifetime of the process so repeated map loads do
    not hit the network again. Nominatim's usage policy (one request per
    second, descriptive User-Agent) is respected.
    """
    key = address.strip()
    if key in GEOCODE_CACHE:
        return GEOCODE_CACHE[key]
    try:
        params = urllib.parse.urlencode({"format": "jsonv2", "limit": 1, "q": key})
        url = f"https://nominatim.openstreetmap.org/search?{params}"
        request = urllib.request.Request(url, headers={"User-Agent": NOMINATIM_USER_AGENT})
        with urllib.request.urlopen(request, timeout=10) as response:
            data = json.loads(response.read().decode("utf-8"))
        result = (float(data[0]["lat"]), float(data[0]["lon"])) if data else None
    except Exception:
        result = None
    GEOCODE_CACHE[key] = result
    return result


@asynccontextmanager
async def lifespan(_app):
    with connect() as connection:
        for migration_name in ("003_auth_and_task_workflow.sql", "004_map_locations.sql"):
            migration = Path(__file__).parent / "database" / "postgres" / migration_name
            connection.execute(migration.read_text(encoding="utf-8"), prepare=False)
        connection.execute(
            """
            INSERT INTO simulation_clock (clock_key)
            VALUES (TRUE)
            ON CONFLICT (clock_key) DO NOTHING
            """
        )
        admin_email = os.environ.get("ADMIN_EMAIL", "").strip().lower()
        admin_password = os.environ.get("ADMIN_PASSWORD", "")
        if not admin_email or not admin_password:
            raise RuntimeError("Set ADMIN_EMAIL and ADMIN_PASSWORD to bootstrap the Kotova administrator")
        if len(admin_password) < 12:
            raise RuntimeError("ADMIN_PASSWORD must contain at least 12 characters")
        administrator = connection.execute(
            """
            SELECT e.employee_id
            FROM employees e
            JOIN administrators a USING (employee_id)
            WHERE lower(e.email) = %s AND e.is_active
            """,
            (admin_email,),
        ).fetchone()
        if administrator is None:
            raise RuntimeError("ADMIN_EMAIL must match an active administrator in the database")
        connection.execute(
            """
            INSERT INTO employee_credentials (employee_id, password_hash)
            VALUES (%s, %s)
            ON CONFLICT (employee_id) DO NOTHING
            """,
            (administrator["employee_id"], hash_password(admin_password)),
        )
    yield


app = FastAPI(title="Kotova API", docs_url=None, redoc_url=None, lifespan=lifespan)


class CleaningRequestInput(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    email: str = Field(min_length=3, max_length=254)
    address: str = Field(min_length=1, max_length=500)
    size: str = Field(min_length=1, max_length=80)
    service: str = Field(min_length=1, max_length=120)
    date: date
    notes: str = Field(default="", max_length=4000)

    @field_validator("name", "email", "address", "size", "service")
    @classmethod
    def strip_required_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("This field cannot be blank")
        return value

    @field_validator("email")
    @classmethod
    def validate_email_shape(cls, value: str) -> str:
        if "@" not in value or value.startswith("@") or value.endswith("@"):
            raise ValueError("Enter a valid email address")
        return value


class ScheduleInput(BaseModel):
    cleaner_id: UUID
    schedule_date: date
    start_time: time
    end_time: time


class LoginInput(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=1024)


class DemoProfileSwitchInput(BaseModel):
    profile_id: UUID
    role: Literal["manager", "customer", "cleaner"]


class CleanerCredentialInput(BaseModel):
    password: str = Field(min_length=12, max_length=1024)


class CompletionInput(BaseModel):
    outcome: str = Field(default="completed", pattern="^(completed|issue)$")
    issue: str = Field(default="", max_length=2000)

    @field_validator("issue")
    @classmethod
    def strip_issue(cls, value: str) -> str:
        return value.strip()


class ResolveCompletionInput(BaseModel):
    resolution: str = Field(pattern="^(complete|reopen)$")
    note: str = Field(min_length=1, max_length=2000)

    @field_validator("note")
    @classmethod
    def strip_note(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("A resolution note is required")
        return value


class SimulationClockInput(BaseModel):
    simulated_at: datetime
    rate: float = Field(gt=0, le=1000)
    running: bool

    @field_validator("simulated_at")
    @classmethod
    def require_timezone(cls, value: datetime) -> datetime:
        if value.utcoffset() is None:
            raise ValueError("simulated_at must include a timezone")
        return value


def connect():
    try:
        return psycopg.connect(
            host=os.environ["DATABASE_HOST"],
            port=int(os.environ.get("DATABASE_PORT", "5432")),
            dbname=os.environ["DATABASE_NAME"],
            user=os.environ["DATABASE_USER"],
            password=os.environ["DATABASE_PASSWORD"],
            row_factory=dict_row,
        )
    except psycopg.OperationalError as error:
        raise HTTPException(status_code=503, detail="Database is unavailable") from error


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, PASSWORD_ITERATIONS)
    return f"pbkdf2_sha256${PASSWORD_ITERATIONS}${salt.hex()}${digest.hex()}"


def verify_password(password: str, encoded: str) -> bool:
    try:
        algorithm, iterations, salt_hex, digest_hex = encoded.split("$")
        if algorithm != "pbkdf2_sha256":
            return False
        digest = hashlib.pbkdf2_hmac(
            "sha256", password.encode(), bytes.fromhex(salt_hex), int(iterations)
        )
        return hmac.compare_digest(digest.hex(), digest_hex)
    except (ValueError, TypeError):
        return False


def user_from_token(connection, token: str | None):
    if not token:
        return None
    token_hash = hashlib.sha256(token.encode()).hexdigest()
    return connection.execute(
        """
        SELECT e.employee_id AS id, e.full_name AS name, e.email,
               EXISTS (SELECT 1 FROM administrators a WHERE a.employee_id = e.employee_id) AS is_admin,
               EXISTS (SELECT 1 FROM cleaners c WHERE c.employee_id = e.employee_id) AS is_cleaner
        FROM auth_sessions s
        JOIN employees e USING (employee_id)
        WHERE s.token_hash = %s AND s.expires_at > now() AND e.is_active
        """,
        (token_hash,),
    ).fetchone()


def issue_session(connection, employee_id: UUID) -> str:
    token = secrets.token_urlsafe(32)
    connection.execute("DELETE FROM auth_sessions WHERE expires_at <= now()")
    connection.execute(
        """
        INSERT INTO auth_sessions (token_hash, employee_id, expires_at)
        VALUES (%s, %s, now() + %s)
        """,
        (hashlib.sha256(token.encode()).hexdigest(), employee_id, SESSION_DURATION),
    )
    return token


def current_session_token(request: Request) -> str | None:
    token = request.cookies.get(SESSION_COOKIE)
    if not token:
        authorization = request.headers.get("authorization", "")
        if authorization.lower().startswith("bearer "):
            token = authorization[7:].strip()
    return token


def authenticated_user(request: Request):
    with connect() as connection:
        user = user_from_token(connection, current_session_token(request))
    if user is None:
        raise HTTPException(status_code=401, detail="Sign in to continue")
    return user


def manager_user(user=Depends(authenticated_user)):
    if not user["is_admin"]:
        raise HTTPException(status_code=403, detail="Administrator access required")
    return user


def cleaner_user(user=Depends(authenticated_user)):
    if not user["is_cleaner"]:
        raise HTTPException(status_code=403, detail="Cleaner access required")
    return user


def read_clock(connection):
    clock = connection.execute(
        """
        SELECT simulated_at
                   + CASE WHEN running
                          THEN (clock_timestamp() - updated_at) * rate
                          ELSE interval '0 seconds'
                     END AS simulated_at,
               rate, running
        FROM simulation_clock
        WHERE clock_key = TRUE
        """
    ).fetchone()
    return {
        **clock,
        "simulated_date": clock["simulated_at"].astimezone(ZoneInfo("Europe/Helsinki")).date().isoformat(),
    }


@app.get("/api/health")
def health():
    with connect() as connection:
        connection.execute("SELECT 1")
    return {"status": "ok"}


@app.get("/api/auth/session")
def get_auth_session(request: Request):
    with connect() as connection:
        user = user_from_token(connection, current_session_token(request))
    if user is None:
        return {
            "authenticated": False,
            "demo_profile_switching": DEMO_PROFILE_SWITCHING,
        }
    return {
        "authenticated": True,
        "employee": user,
        "demo_profile_switching": DEMO_PROFILE_SWITCHING,
    }


@app.post("/api/auth/login")
def login(data: LoginInput, response: Response):
    with connect() as connection:
        credential = connection.execute(
            """
            SELECT c.password_hash, e.employee_id AS id, e.full_name AS name, e.email,
                   EXISTS (SELECT 1 FROM administrators a WHERE a.employee_id = e.employee_id) AS is_admin,
                   EXISTS (SELECT 1 FROM cleaners cl WHERE cl.employee_id = e.employee_id) AS is_cleaner
            FROM employees e
            JOIN employee_credentials c USING (employee_id)
            WHERE lower(e.email) = lower(%s) AND e.is_active
            """,
            (data.email.strip(),),
        ).fetchone()
        if credential is None or not verify_password(data.password, credential["password_hash"]):
            raise HTTPException(status_code=401, detail="Email or password is incorrect")
        token = issue_session(connection, credential["id"])
    response.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=int(SESSION_DURATION.total_seconds()),
        httponly=True,
        secure=os.environ.get("COOKIE_SECURE", "").lower() == "true",
        samesite="strict",
        path="/",
    )
    return {
        "authenticated": True,
        "employee": {key: credential[key] for key in ("id", "name", "email", "is_admin", "is_cleaner")},
    }


@app.get("/api/profiles")
def list_profiles(role: Literal["manager", "customer", "cleaner"] = Query()):
    if not DEMO_PROFILE_SWITCHING:
        raise HTTPException(status_code=403, detail="Demo profile switching is disabled")
    with connect() as connection:
        if role == "customer":
            return connection.execute(
                """
                SELECT customer_id AS id, full_name AS name, email
                FROM customers
                ORDER BY lower(full_name), lower(email)
                """
            ).fetchall()
        if role == "manager":
            return connection.execute(
                """
                SELECT e.employee_id AS id, e.full_name AS name, e.email
                FROM administrators a
                JOIN employees e USING (employee_id)
                WHERE e.is_active
                ORDER BY lower(e.full_name)
                """
            ).fetchall()
        return connection.execute(
            """
            SELECT e.employee_id AS id, e.full_name AS name, e.email
            FROM cleaners c
            JOIN employees e USING (employee_id)
            WHERE e.is_active
            ORDER BY lower(e.full_name)
            """
        ).fetchall()


@app.post("/api/auth/demo-switch")
def demo_switch_profile(
    data: DemoProfileSwitchInput,
    request: Request,
    response: Response,
):
    if not DEMO_PROFILE_SWITCHING:
        raise HTTPException(status_code=403, detail="Demo profile switching is disabled")
    old_token = current_session_token(request)
    with connect() as connection:
        if old_token:
            connection.execute(
                "DELETE FROM auth_sessions WHERE token_hash = %s",
                (hashlib.sha256(old_token.encode()).hexdigest(),),
            )
        if data.role == "customer":
            profile = connection.execute(
                """
                SELECT customer_id AS id, full_name AS name, email
                FROM customers
                WHERE customer_id = %s
                """,
                (data.profile_id,),
            ).fetchone()
            if profile is None:
                raise HTTPException(status_code=404, detail="Customer profile not found")
            response.delete_cookie(
                SESSION_COOKIE,
                path="/",
                httponly=True,
                secure=os.environ.get("COOKIE_SECURE", "").lower() == "true",
                samesite="strict",
            )
            return {"role": "customer", "profile": profile}

        role_table = "administrators" if data.role == "manager" else "cleaners"
        profile = connection.execute(
            f"""
            SELECT e.employee_id AS id, e.full_name AS name, e.email,
                   EXISTS (SELECT 1 FROM administrators a WHERE a.employee_id = e.employee_id) AS is_admin,
                   EXISTS (SELECT 1 FROM cleaners c WHERE c.employee_id = e.employee_id) AS is_cleaner
            FROM {role_table} role
            JOIN employees e USING (employee_id)
            WHERE e.employee_id = %s AND e.is_active
            """,
            (data.profile_id,),
        ).fetchone()
        if profile is None:
            raise HTTPException(status_code=404, detail=f"{data.role.title()} profile not found")
        token = issue_session(connection, profile["id"])
    response.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=int(SESSION_DURATION.total_seconds()),
        httponly=True,
        secure=os.environ.get("COOKIE_SECURE", "").lower() == "true",
        samesite="strict",
        path="/",
    )
    return {"role": data.role, "profile": profile}


@app.post("/api/auth/logout", status_code=204)
def logout(request: Request, response: Response, _user=Depends(authenticated_user)):
    token = current_session_token(request)
    if token:
        with connect() as connection:
            connection.execute(
                "DELETE FROM auth_sessions WHERE token_hash = %s",
                (hashlib.sha256(token.encode()).hexdigest(),),
            )
    response.delete_cookie(
        SESSION_COOKIE,
        path="/",
        httponly=True,
        secure=os.environ.get("COOKIE_SECURE", "").lower() == "true",
        samesite="strict",
    )


@app.get("/api/time")
def get_simulation_time():
    with connect() as connection:
        return read_clock(connection)


@app.put("/api/time")
def update_simulation_time(data: SimulationClockInput):
    with connect() as connection:
        connection.execute(
            """
            UPDATE simulation_clock
            SET simulated_at = %s, rate = %s, running = %s,
                updated_at = clock_timestamp()
            WHERE clock_key = TRUE
            """,
            (data.simulated_at.astimezone(timezone.utc), data.rate, data.running),
        )
        return read_clock(connection)


@app.get("/api/cleaners")
def list_cleaners(user=Depends(authenticated_user)):
    with connect() as connection:
        if user["is_admin"]:
            return connection.execute(
                """
                SELECT e.employee_id AS id, e.full_name AS name, e.email, c.calendar_id
                FROM cleaners cl
                JOIN employees e USING (employee_id)
                JOIN cleaner_calendars c ON c.cleaner_id = cl.employee_id
                WHERE e.is_active
                ORDER BY e.full_name
                """
            ).fetchall()
        if user["is_cleaner"]:
            return connection.execute(
                """
                SELECT e.employee_id AS id, e.full_name AS name, e.email, c.calendar_id
                FROM cleaners cl
                JOIN employees e USING (employee_id)
                JOIN cleaner_calendars c ON c.cleaner_id = cl.employee_id
                WHERE e.employee_id = %s AND e.is_active
                """,
                (user["id"],),
            ).fetchall()
    raise HTTPException(status_code=403, detail="Cleaner access required")


@app.get("/api/requests")
def list_requests(_user=Depends(manager_user)):
    with connect() as connection:
        return connection.execute(
            """
            SELECT r.request_id AS id, customer.full_name AS name, customer.email,
                   r.service_address AS address, r.home_size AS size,
                   r.service_type AS service, r.preferred_date AS date,
                   r.notes, r.status, COALESCE(cleaner.full_name, '') AS cleaner
            FROM cleaning_requests r
            JOIN customers customer USING (customer_id)
            LEFT JOIN tasks t ON t.request_id = r.request_id
                              AND t.status IN ('SCHEDULED', 'IN_PROGRESS', 'COMPLETED')
            LEFT JOIN cleaner_calendars calendar USING (calendar_id)
            LEFT JOIN cleaners cl ON cl.employee_id = calendar.cleaner_id
            LEFT JOIN employees cleaner ON cleaner.employee_id = cl.employee_id
            ORDER BY r.created_at DESC
            """
        ).fetchall()


@app.get("/api/map-locations")
def list_map_locations(_user=Depends(manager_user)):
    """Return one geocoded location per distinct customer address.

    Addresses still missing coordinates are geocoded on the fly (best effort;
    Nominatim is rate-limited to one request per second and results are cached
    for the life of the process). One marker per distinct customer address is
    returned, using the most recent request for that address.
    """
    with connect() as connection:
        rows = [
            dict(row)
            for row in connection.execute(
                """
                SELECT r.request_id, r.service_address, c.full_name AS customer,
                       c.email, r.latitude, r.longitude, r.status,
                       r.preferred_date AS date, r.created_at
                FROM cleaning_requests r
                JOIN customers c USING (customer_id)
                ORDER BY r.service_address, r.created_at DESC
                """
            ).fetchall()
        ]
        # Best-effort backfill: geocode any address still missing coordinates.
        for row in rows:
            if row["latitude"] is not None and row["longitude"] is not None:
                continue
            location = geocode_address(row["service_address"])
            if location is not None:
                connection.execute(
                    "UPDATE cleaning_requests SET latitude = %s, longitude = %s WHERE request_id = %s",
                    (location[0], location[1], row["request_id"]),
                )
                row["latitude"], row["longitude"] = location
    # Keep one location per distinct customer address (most recent request).
    seen: dict[str, dict] = {}
    for row in rows:
        if row["service_address"] not in seen:
            seen[row["service_address"]] = row
    return [
        {
            "address": row["service_address"],
            "customer": row["customer"],
            "email": row["email"],
            "latitude": row["latitude"],
            "longitude": row["longitude"],
            "request_id": row["request_id"],
            "status": row["status"],
            "date": row["date"],
        }
        for row in seen.values()
        if row["latitude"] is not None and row["longitude"] is not None
    ]


@app.get("/api/summary")
def summary(_user=Depends(manager_user)):
    with connect() as connection:
        row = connection.execute(
            """
            WITH virtual_clock AS (
                SELECT simulated_at
                           + CASE WHEN running
                                  THEN (clock_timestamp() - updated_at) * rate
                                  ELSE interval '0 seconds'
                             END AS instant
                FROM simulation_clock
                WHERE clock_key = TRUE
            )
            SELECT
                (SELECT count(*)
                 FROM tasks t
                 JOIN cleaner_calendars calendar USING (calendar_id)
                 WHERE t.status IN ('SCHEDULED', 'IN_PROGRESS')
                   AND (t.scheduled_start AT TIME ZONE calendar.timezone)::date
                       = (virtual_clock.instant AT TIME ZONE calendar.timezone)::date
                ) AS today_tasks,
                (SELECT count(*)
                 FROM tasks t
                 WHERE t.status = 'COMPLETED'
                   AND t.scheduled_end >= date_trunc('week', virtual_clock.instant AT TIME ZONE 'Europe/Helsinki') AT TIME ZONE 'Europe/Helsinki'
                   AND t.scheduled_end < (date_trunc('week', virtual_clock.instant AT TIME ZONE 'Europe/Helsinki') + interval '7 days') AT TIME ZONE 'Europe/Helsinki'
                ) AS completed_this_week
            FROM virtual_clock
            """
        ).fetchone()
        open_requests = connection.execute(
            "SELECT count(*) AS count FROM cleaning_requests WHERE status = 'PENDING'"
        ).fetchone()["count"]
    return {
        "today_tasks": row["today_tasks"],
        "open_requests": open_requests,
        "completed_this_week": row["completed_this_week"],
    }


@app.get("/api/tasks")
def list_tasks(
    start: date = Query(),
    end: date = Query(),
    cleaner_id: UUID | None = Query(default=None),
    user=Depends(authenticated_user),
):
    if end < start:
        raise HTTPException(status_code=422, detail="'end' must not precede 'start'")
    if user["is_cleaner"] and not user["is_admin"]:
        cleaner_id = user["id"]
    elif not user["is_admin"]:
        raise HTTPException(status_code=403, detail="Cleaner or administrator access required")
    with connect() as connection:
        return connection.execute(
            """
            SELECT t.task_id AS id, r.request_id AS request_id,
                   calendar.cleaner_id, cleaner.full_name AS cleaner,
                   customer.full_name AS customer,
                   r.service_address AS address, r.service_type AS service,
                   r.home_size AS size,
                   t.scheduled_start, t.scheduled_end,
                   (t.scheduled_start AT TIME ZONE calendar.timezone)::date AS schedule_date,
                   to_char(t.scheduled_start AT TIME ZONE calendar.timezone, 'FMHH12:MI AM') AS time,
                   to_char(t.scheduled_start AT TIME ZONE calendar.timezone, 'HH24:MI') AS start_time,
                   to_char(t.scheduled_end AT TIME ZONE calendar.timezone, 'HH24:MI') AS end_time,
                   t.status, t.cleaner_confirmed_at, t.started_at, t.completed_at,
                   EXISTS (
                       SELECT 1 FROM task_completion_reports report
                       WHERE report.task_id = t.task_id AND report.status = 'OPEN'
                   ) AS has_open_completion_report
            FROM tasks t
            JOIN cleaner_calendars calendar USING (calendar_id)
            JOIN employees cleaner ON cleaner.employee_id = calendar.cleaner_id
            JOIN cleaning_requests r USING (request_id)
            JOIN customers customer USING (customer_id)
            WHERE (%s::uuid IS NULL OR calendar.cleaner_id = %s)
              AND (t.scheduled_start AT TIME ZONE calendar.timezone)::date BETWEEN %s AND %s
              AND t.status <> 'CANCELLED'
            ORDER BY t.scheduled_start
            """,
            (cleaner_id, cleaner_id, start, end),
        ).fetchall()


@app.get("/api/completion-reports")
def list_completion_reports(_user=Depends(manager_user)):
    with connect() as connection:
        return connection.execute(
            """
            SELECT report.report_id AS id, report.task_id,
                   cleaner.full_name AS cleaner, customer.full_name AS customer,
                   report.issue, report.created_at,
                   task.scheduled_start, task.scheduled_end
            FROM task_completion_reports report
            JOIN tasks task USING (task_id)
            JOIN employees cleaner ON cleaner.employee_id = report.cleaner_id
            JOIN cleaning_requests request USING (request_id)
            JOIN customers customer USING (customer_id)
            WHERE report.status = 'OPEN'
            ORDER BY report.created_at
            """
        ).fetchall()


@app.put("/api/cleaners/{cleaner_id}/credentials", status_code=204)
def set_cleaner_credentials(
    cleaner_id: UUID,
    data: CleanerCredentialInput,
    _user=Depends(manager_user),
):
    with connect() as connection:
        cleaner = connection.execute(
            """
            SELECT c.employee_id
            FROM cleaners c
            JOIN employees e USING (employee_id)
            WHERE c.employee_id = %s AND e.is_active
            """,
            (cleaner_id,),
        ).fetchone()
        if cleaner is None:
            raise HTTPException(status_code=404, detail="Cleaner not found")
        connection.execute(
            """
            INSERT INTO employee_credentials (employee_id, password_hash)
            VALUES (%s, %s)
            ON CONFLICT (employee_id)
            DO UPDATE SET password_hash = EXCLUDED.password_hash, updated_at = now()
            """,
            (cleaner_id, hash_password(data.password)),
        )
        connection.execute("DELETE FROM auth_sessions WHERE employee_id = %s", (cleaner_id,))


@app.post("/api/requests", status_code=201)
def create_request(data: CleaningRequestInput):
    # Geocode outside the database transaction so a slow map lookup never holds
    # a connection open or prevents a request from being created.
    location = geocode_address(data.address)
    with connect() as connection:
        simulated_now = read_clock(connection)["simulated_at"]
        simulated_date = simulated_now.astimezone(ZoneInfo("Europe/Helsinki")).date()
        if data.date < simulated_date:
            raise HTTPException(status_code=422, detail="Preferred date cannot be before simulated today")
        customer = connection.execute(
            """
            INSERT INTO customers (full_name, email)
            VALUES (%s, %s)
            ON CONFLICT (lower(email))
            DO UPDATE SET full_name = EXCLUDED.full_name
            RETURNING customer_id
            """,
            (data.name, data.email),
        ).fetchone()
        request = connection.execute(
            """
            INSERT INTO cleaning_requests (
                customer_id, service_type, home_size, service_address,
                preferred_date, notes, latitude, longitude
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            RETURNING request_id AS id, status
            """,
            (
                customer["customer_id"],
                data.service,
                data.size,
                data.address,
                data.date,
                data.notes,
                location[0] if location else None,
                location[1] if location else None,
            ),
        ).fetchone()
    return request


SERVICE_BASE_HOURS = {
    "Studio / 1 bedroom": 2.0,
    "2 bedrooms": 3.0,
    "3 bedrooms": 4.0,
    "4+ bedrooms": 5.0,
}


def estimate_duration(home_size: str, service_type: str) -> timedelta:
    hours = SERVICE_BASE_HOURS.get(home_size, 3.0)
    if service_type in ("Deep clean", "Move in / move out"):
        hours += 1.0
    return timedelta(minutes=int(hours * 60))


def find_available_slot(connection, request_row, simulated_now: datetime):
    duration = estimate_duration(request_row["home_size"], request_row["service_type"])
    cleaners = connection.execute(
        """
        SELECT cc.calendar_id, cc.cleaner_id, cc.timezone, e.full_name AS cleaner_name
        FROM cleaner_calendars cc
        JOIN cleaners c ON c.employee_id = cc.cleaner_id
        JOIN employees e ON e.employee_id = c.employee_id
        WHERE e.is_active
        ORDER BY e.full_name
        """
    ).fetchall()
    if not cleaners:
        return None

    for day_offset in range(14):
        candidate_date = request_row["preferred_date"] + timedelta(days=day_offset)
        scored_cleaners = []
        for cleaner in cleaners:
            tz = ZoneInfo(cleaner["timezone"])
            day_start_utc = datetime.combine(candidate_date, time(0, 0), tz).astimezone(timezone.utc)
            day_end_utc = day_start_utc + timedelta(days=1)
            existing = connection.execute(
                """
                SELECT scheduled_start, scheduled_end
                FROM tasks
                WHERE calendar_id = %s
                  AND status IN ('SCHEDULED', 'IN_PROGRESS')
                  AND scheduled_end > %s
                  AND scheduled_start < %s
                ORDER BY scheduled_start
                """,
                (cleaner["calendar_id"], day_start_utc, day_end_utc),
            ).fetchall()
            scored_cleaners.append((len(existing), cleaner, tz, existing))

        scored_cleaners.sort(key=lambda item: item[0])

        for _, cleaner, tz, existing in scored_cleaners:
            work_start = datetime.combine(candidate_date, time(8, 0), tz)
            work_end = datetime.combine(candidate_date, time(18, 0), tz)
            slot_start = work_start
            while slot_start + duration <= work_end:
                slot_end = slot_start + duration
                slot_start_utc = slot_start.astimezone(timezone.utc)
                slot_end_utc = slot_end.astimezone(timezone.utc)
                if slot_start_utc >= simulated_now:
                    overlaps = any(
                        task["scheduled_start"] < slot_end_utc and slot_start_utc < task["scheduled_end"]
                        for task in existing
                    )
                    if not overlaps:
                        return cleaner, slot_start_utc, slot_end_utc
                slot_start += timedelta(minutes=30)
    return None


@app.post("/api/requests/auto-schedule")
def auto_schedule_all_requests(user=Depends(manager_user)):
    scheduled = []
    failed = []
    with connect() as connection:
        simulated_now = read_clock(connection)["simulated_at"]
        pending = connection.execute(
            """
            SELECT request_id, home_size, service_type, preferred_date
            FROM cleaning_requests
            WHERE status = 'PENDING'
            ORDER BY preferred_date, created_at
            FOR UPDATE
            """
        ).fetchall()
        for req in pending:
            match = find_available_slot(connection, req, simulated_now)
            if match is None:
                failed.append(str(req["request_id"]))
                continue
            cleaner, start_utc, end_utc = match
            connection.execute(
                "UPDATE cleaning_requests SET status = 'ACCEPTED' WHERE request_id = %s",
                (req["request_id"],),
            )
            task = connection.execute(
                """
                INSERT INTO tasks (
                    request_id, calendar_id, assigned_by_admin_id,
                    scheduled_start, scheduled_end
                )
                VALUES (%s, %s, %s, %s, %s)
                RETURNING task_id AS id
                """,
                (req["request_id"], cleaner["calendar_id"], user["id"], start_utc, end_utc),
            ).fetchone()
            scheduled.append({
                "id": task["id"],
                "request_id": req["request_id"],
                "cleaner_id": cleaner["cleaner_id"],
                "cleaner": cleaner["cleaner_name"],
                "scheduled_start": start_utc,
                "scheduled_end": end_utc,
                "status": "SCHEDULED",
            })
    return {"scheduled": scheduled, "failed": failed}


@app.post("/api/requests/{request_id}/auto-schedule", status_code=201)
def auto_schedule_request(request_id: UUID, user=Depends(manager_user)):
    with connect() as connection:
        simulated_now = read_clock(connection)["simulated_at"]
        req = connection.execute(
            """
            SELECT request_id, home_size, service_type, preferred_date, status
            FROM cleaning_requests
            WHERE request_id = %s
            FOR UPDATE
            """,
            (request_id,),
        ).fetchone()
        if req is None:
            raise HTTPException(status_code=404, detail="Cleaning request not found")
        if req["status"] != "PENDING":
            raise HTTPException(status_code=409, detail="Request is no longer pending")

        match = find_available_slot(connection, req, simulated_now)
        if match is None:
            raise HTTPException(status_code=409, detail="No cleaner availability found in the next 14 days")

        cleaner, start_utc, end_utc = match
        connection.execute(
            "UPDATE cleaning_requests SET status = 'ACCEPTED' WHERE request_id = %s",
            (request_id,),
        )
        task = connection.execute(
            """
            INSERT INTO tasks (
                request_id, calendar_id, assigned_by_admin_id,
                scheduled_start, scheduled_end
            )
            VALUES (%s, %s, %s, %s, %s)
            RETURNING task_id AS id
            """,
            (request_id, cleaner["calendar_id"], user["id"], start_utc, end_utc),
        ).fetchone()
    return {
        "id": task["id"],
        "request_id": request_id,
        "cleaner_id": cleaner["cleaner_id"],
        "cleaner": cleaner["cleaner_name"],
        "scheduled_start": start_utc,
        "scheduled_end": end_utc,
        "status": "SCHEDULED",
    }


@app.post("/api/requests/{request_id}/schedule", status_code=201)
def schedule_request(request_id: UUID, data: ScheduleInput, user=Depends(manager_user)):
    if data.end_time <= data.start_time:
        raise HTTPException(status_code=422, detail="End time must be after start time")

    try:
        with connect() as connection:
            simulated_now = read_clock(connection)["simulated_at"]
            request = connection.execute(
                """
                SELECT request_id, preferred_date, status
                FROM cleaning_requests
                WHERE request_id = %s
                FOR UPDATE
                """,
                (request_id,),
            ).fetchone()
            if request is None:
                raise HTTPException(status_code=404, detail="Cleaning request not found")
            if request["status"] != "PENDING":
                raise HTTPException(status_code=409, detail="Request is no longer pending")

            calendar = connection.execute(
                """
                SELECT cc.calendar_id, cc.timezone
                FROM cleaner_calendars cc
                JOIN employees e ON e.employee_id = cc.cleaner_id
                WHERE cc.cleaner_id = %s AND e.is_active
                """,
                (data.cleaner_id,),
            ).fetchone()
            if calendar is None:
                raise HTTPException(status_code=404, detail="Cleaner calendar not found")

            try:
                local_timezone = ZoneInfo(calendar["timezone"])
            except ZoneInfoNotFoundError as error:
                raise HTTPException(status_code=500, detail="Cleaner calendar has an invalid timezone") from error

            start = datetime.combine(data.schedule_date, data.start_time, local_timezone)
            end = datetime.combine(data.schedule_date, data.end_time, local_timezone)
            if start.astimezone(timezone.utc) < simulated_now:
                raise HTTPException(status_code=422, detail="A task cannot be scheduled in the past")
            connection.execute(
                "UPDATE cleaning_requests SET status = 'ACCEPTED' WHERE request_id = %s",
                (request_id,),
            )
            task = connection.execute(
                """
                INSERT INTO tasks (
                    request_id, calendar_id, assigned_by_admin_id,
                    scheduled_start, scheduled_end
                )
                SELECT %s, %s, administrator.employee_id, %s, %s
                FROM administrators AS administrator
                WHERE administrator.employee_id = %s
                RETURNING task_id AS id
                """,
                (
                    request_id,
                    calendar["calendar_id"],
                    start.astimezone(timezone.utc),
                    end.astimezone(timezone.utc),
                    user["id"],
                ),
            ).fetchone()
            if task is None:
                raise HTTPException(status_code=403, detail="Administrator access required")
    except psycopg.errors.ExclusionViolation as error:
        raise HTTPException(
            status_code=409,
            detail="That cleaner already has a task during this time",
        ) from error

    return {"id": task["id"], "status": "SCHEDULED"}


@app.post("/api/requests/{request_id}/cancel", status_code=204)
def cancel_request(request_id: UUID, _user=Depends(manager_user)):
    with connect() as connection:
        result = connection.execute(
            """
            UPDATE cleaning_requests
            SET status = 'CANCELLED'
            WHERE request_id = %s AND status = 'PENDING'
            """,
            (request_id,),
        )
        if result.rowcount == 0:
            exists = connection.execute(
                "SELECT 1 FROM cleaning_requests WHERE request_id = %s",
                (request_id,),
            ).fetchone()
            if exists is None:
                raise HTTPException(status_code=404, detail="Cleaning request not found")
            raise HTTPException(status_code=409, detail="Only pending requests can be cancelled here")


@app.post("/api/tasks/{task_id}/confirm")
def confirm_task(task_id: UUID, user=Depends(cleaner_user)):
    with connect() as connection:
        now = read_clock(connection)["simulated_at"]
        task = connection.execute(
            """
            SELECT task.status, task.cleaner_confirmed_at, calendar.cleaner_id
            FROM tasks task
            JOIN cleaner_calendars calendar USING (calendar_id)
            WHERE task.task_id = %s
            FOR UPDATE OF task
            """,
            (task_id,),
        ).fetchone()
        if task is None:
            raise HTTPException(status_code=404, detail="Task not found")
        if task["cleaner_id"] != user["id"]:
            raise HTTPException(status_code=403, detail="This task is assigned to another cleaner")
        if task["status"] != "SCHEDULED":
            raise HTTPException(status_code=409, detail="Only scheduled tasks can be confirmed")
        if task["cleaner_confirmed_at"] is None:
            connection.execute(
                "UPDATE tasks SET cleaner_confirmed_at = %s WHERE task_id = %s",
                (now, task_id),
            )
    return {"id": task_id, "status": "SCHEDULED", "confirmed": True}


@app.post("/api/tasks/{task_id}/decline", status_code=204)
def decline_task(task_id: UUID, user=Depends(cleaner_user)):
    with connect() as connection:
        task = connection.execute(
            """
            SELECT task.request_id, task.status, task.cleaner_confirmed_at, calendar.cleaner_id
            FROM tasks task
            JOIN cleaner_calendars calendar USING (calendar_id)
            WHERE task.task_id = %s
            FOR UPDATE OF task
            """,
            (task_id,),
        ).fetchone()
        if task is None:
            raise HTTPException(status_code=404, detail="Task not found")
        if task["cleaner_id"] != user["id"]:
            raise HTTPException(status_code=403, detail="This task is assigned to another cleaner")
        if task["status"] != "SCHEDULED":
            raise HTTPException(status_code=409, detail="Only scheduled tasks can be declined")
        if task["cleaner_confirmed_at"] is not None:
            raise HTTPException(status_code=409, detail="Confirmed tasks cannot be declined")
        connection.execute("DELETE FROM tasks WHERE task_id = %s", (task_id,))
        connection.execute(
            "UPDATE cleaning_requests SET status = 'PENDING' WHERE request_id = %s",
            (task["request_id"],),
        )


@app.post("/api/tasks/{task_id}/start")
def start_task(task_id: UUID, user=Depends(cleaner_user)):
    with connect() as connection:
        now = read_clock(connection)["simulated_at"]
        task = connection.execute(
            """
            SELECT task.status, task.scheduled_start, task.cleaner_confirmed_at, calendar.cleaner_id
            FROM tasks task
            JOIN cleaner_calendars calendar USING (calendar_id)
            WHERE task.task_id = %s
            FOR UPDATE OF task
            """,
            (task_id,),
        ).fetchone()
        if task is None:
            raise HTTPException(status_code=404, detail="Task not found")
        if task["cleaner_id"] != user["id"]:
            raise HTTPException(status_code=403, detail="This task is assigned to another cleaner")
        if task["status"] != "SCHEDULED":
            raise HTTPException(status_code=409, detail="Only scheduled tasks can be started")
        if task["cleaner_confirmed_at"] is None:
            raise HTTPException(status_code=409, detail="Confirm the task before starting it")
        connection.execute(
            "UPDATE tasks SET status = 'IN_PROGRESS', started_at = %s WHERE task_id = %s",
            (now, task_id),
        )
    return {"id": task_id, "status": "IN_PROGRESS"}


@app.post("/api/tasks/{task_id}/complete")
def complete_task(task_id: UUID, data: CompletionInput, user=Depends(cleaner_user)):
    if data.outcome == "issue" and not data.issue:
        raise HTTPException(status_code=422, detail="Describe the issue before submitting")
    with connect() as connection:
        now = read_clock(connection)["simulated_at"]
        task = connection.execute(
            """
            SELECT task.status, calendar.cleaner_id
            FROM tasks task
            JOIN cleaner_calendars calendar USING (calendar_id)
            WHERE task.task_id = %s
            FOR UPDATE OF task
            """,
            (task_id,),
        ).fetchone()
        if task is None:
            raise HTTPException(status_code=404, detail="Task not found")
        if task["cleaner_id"] != user["id"]:
            raise HTTPException(status_code=403, detail="This task is assigned to another cleaner")
        if task["status"] != "IN_PROGRESS":
            raise HTTPException(status_code=409, detail="Start the task before reporting its outcome")
        open_report = connection.execute(
            """
            SELECT 1 FROM task_completion_reports
            WHERE task_id = %s AND status = 'OPEN'
            """,
            (task_id,),
        ).fetchone()
        if data.outcome == "issue":
            if open_report:
                raise HTTPException(status_code=409, detail="A completion issue is already awaiting review")
            report = connection.execute(
                """
                INSERT INTO task_completion_reports (task_id, cleaner_id, issue)
                VALUES (%s, %s, %s)
                RETURNING report_id AS id
                """,
                (task_id, user["id"], data.issue),
            ).fetchone()
            return {"id": task_id, "status": "IN_PROGRESS", "report_id": report["id"]}
        if open_report:
            raise HTTPException(status_code=409, detail="Resolve the open completion issue before completing the task")
        connection.execute(
            """
            UPDATE tasks
            SET status = 'COMPLETED', completed_at = %s
            WHERE task_id = %s
            """,
            (now, task_id),
        )
    return {"id": task_id, "status": "COMPLETED"}


@app.post("/api/tasks/{task_id}/cancel", status_code=204)
def cancel_task(task_id: UUID, _user=Depends(manager_user)):
    with connect() as connection:
        task = connection.execute(
            "SELECT request_id, status FROM tasks WHERE task_id = %s FOR UPDATE",
            (task_id,),
        ).fetchone()
        if task is None:
            raise HTTPException(status_code=404, detail="Task not found")
        if task["status"] not in ("SCHEDULED", "IN_PROGRESS"):
            raise HTTPException(status_code=409, detail="Only active tasks can be cancelled")
        open_report = connection.execute(
            """
            SELECT 1 FROM task_completion_reports
            WHERE task_id = %s AND status = 'OPEN'
            """,
            (task_id,),
        ).fetchone()
        if open_report:
            raise HTTPException(status_code=409, detail="Resolve the completion report before cancelling")
        connection.execute(
            "UPDATE tasks SET status = 'CANCELLED' WHERE task_id = %s",
            (task_id,),
        )
        connection.execute(
            "UPDATE cleaning_requests SET status = 'CANCELLED' WHERE request_id = %s",
            (task["request_id"],),
        )


@app.put("/api/tasks/{task_id}/schedule")
def reschedule_task(task_id: UUID, data: ScheduleInput, _user=Depends(manager_user)):
    if data.end_time <= data.start_time:
        raise HTTPException(status_code=422, detail="End time must be after start time")
    try:
        with connect() as connection:
            now = read_clock(connection)["simulated_at"]
            task = connection.execute(
                """
                SELECT task.status, calendar.calendar_id
                FROM tasks task
                JOIN cleaner_calendars calendar USING (calendar_id)
                WHERE task.task_id = %s
                FOR UPDATE OF task
                """,
                (task_id,),
            ).fetchone()
            if task is None:
                raise HTTPException(status_code=404, detail="Task not found")
            if task["status"] != "SCHEDULED":
                raise HTTPException(status_code=409, detail="Only scheduled tasks can be rescheduled")
            calendar = connection.execute(
                """
                SELECT cc.calendar_id, cc.timezone
                FROM cleaner_calendars cc
                JOIN employees e ON e.employee_id = cc.cleaner_id
                WHERE cc.cleaner_id = %s AND e.is_active
                """,
                (data.cleaner_id,),
            ).fetchone()
            if calendar is None:
                raise HTTPException(status_code=404, detail="Cleaner calendar not found")
            try:
                local_timezone = ZoneInfo(calendar["timezone"])
            except ZoneInfoNotFoundError as error:
                raise HTTPException(status_code=500, detail="Cleaner calendar has an invalid timezone") from error
            start = datetime.combine(data.schedule_date, data.start_time, local_timezone)
            end = datetime.combine(data.schedule_date, data.end_time, local_timezone)
            if start.astimezone(timezone.utc) < now:
                raise HTTPException(status_code=422, detail="A task cannot be scheduled in the past")
            connection.execute(
                """
                UPDATE tasks
                SET calendar_id = %s, scheduled_start = %s, scheduled_end = %s,
                    cleaner_confirmed_at = NULL, started_at = NULL
                WHERE task_id = %s
                """,
                (calendar["calendar_id"], start.astimezone(timezone.utc),
                 end.astimezone(timezone.utc), task_id),
            )
    except psycopg.errors.ExclusionViolation as error:
        raise HTTPException(
            status_code=409,
            detail="That cleaner already has a task during this time",
        ) from error
    return {"id": task_id, "status": "SCHEDULED"}


@app.post("/api/completion-reports/{report_id}/resolve")
def resolve_completion_report(
    report_id: UUID,
    data: ResolveCompletionInput,
    user=Depends(manager_user),
):
    with connect() as connection:
        now = read_clock(connection)["simulated_at"]
        report = connection.execute(
            """
            SELECT report.task_id, task.status
            FROM task_completion_reports report
            JOIN tasks task USING (task_id)
            WHERE report.report_id = %s AND report.status = 'OPEN'
            FOR UPDATE OF report, task
            """,
            (report_id,),
        ).fetchone()
        if report is None:
            raise HTTPException(status_code=404, detail="Open completion report not found")
        if report["status"] != "IN_PROGRESS":
            raise HTTPException(status_code=409, detail="Task is no longer in progress")
        report_status = "COMPLETED" if data.resolution == "complete" else "REOPENED"
        task_status = "COMPLETED" if data.resolution == "complete" else "IN_PROGRESS"
        connection.execute(
            """
            UPDATE task_completion_reports
            SET status = %s, resolution_note = %s,
                resolved_by_admin_id = %s, resolved_at = %s
            WHERE report_id = %s
            """,
            (report_status, data.note, user["id"], now, report_id),
        )
        connection.execute(
            """
            UPDATE tasks
            SET status = %s,
                completed_at = CASE WHEN %s = 'COMPLETED' THEN %s ELSE NULL END
            WHERE task_id = %s
            """,
            (task_status, task_status, now, report["task_id"]),
        )
    return {"id": report_id, "status": report_status}


app.mount("/", StaticFiles(directory=Path(__file__).parent / "static", html=True), name="static")
