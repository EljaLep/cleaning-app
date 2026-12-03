# Kotova containers

The app runs as a FastAPI service and stores requests, cleaner calendars, tasks,
and shared simulated time in PostgreSQL. The separate `simulator` service has
its own control website and drives customers and cleaners through the app API.
PostgreSQL data is persisted in the `postgres_data` Docker volume.

## Run locally

1. Copy `.env.example` to `.env` and set unique values for `POSTGRES_PASSWORD`
   and `ADMIN_PASSWORD` (at least 12 characters). The administrator email must
   match an active administrator in the database; the sample database uses
   `morgan@kotova.example`.
2. Start both containers with `docker compose up --build`.
3. Open the app at <http://localhost:8011:80>, <http://localhost:8010:80>, <http://localhost:8012:80>, and optionally the data-simulator at
   <http://localhost:8002>.

When changing the opened app, always choose (or re-choose) the profile to get set credentials. 

The database is not published to the host; the app reaches it over the
Compose-only network. The database schema and sample records are initialized
from `database/postgres/` the first time the data volume is created. The app
applies the idempotent workflow migration at startup, including for existing
volumes.

Staff sign in from the app header. The administrator account is bootstrapped
from `ADMIN_EMAIL` and `ADMIN_PASSWORD` on first startup; changing the
environment password later does not overwrite an existing account password.
Managers can set/reset cleaner passwords in the app. Cleaner accounts see only
their own calendar and can start tasks, complete them, or report an issue.
Manager actions include scheduling, rescheduling, cancellation, and resolving
reported completion issues. Staff sessions expire after 12 hours and use
HTTP-only cookies. Set `COOKIE_SECURE=true` when serving the app over HTTPS.

The top-right profile menu queries database profiles for the currently active
Management, Customer, or Cleaner page each time it opens. Selecting a manager
or cleaner switches the signed-in demo identity; selecting a customer loads
their name and email into the request form. This passwordless profile switch
is a local demo feature (`DEMO_PROFILE_SWITCHING=true` by default in Compose).
Disable it outside local demonstrations; do not expose this prototype to an
untrusted network.

The simulator starts with the shared clock paused. Its controls can set the
Europe/Helsinki date/time, choose a speed multiplier, and enable autonomous
actors. Autonomous customers create one request per six simulated hours;
simulated cleaners start tasks and attempt completion after scheduled end
times. Cleaner actors authenticate with real cleaner accounts. To enable them,
set `SIMULATOR_CLEANER_CREDENTIALS` in `.env` to a JSON object mapping cleaner
emails to their app passwords, for example
`{"alex@kotova.example":"your-cleaner-password"}`. Configure this only after
the manager has created that cleaner account in the app. Cleaner actors may
also report a simulated issue for manager review.
Simulator requests use fictional customer data and real public venue addresses
in Helsinki, Espoo, and Vantaa.

The UI/API is a local development prototype. It has basic employee
authentication but is not a hardened public production service; do not expose
it to an untrusted network.

## End-to-end tests

The Playwright tests serve the frontend locally and mock API responses, so they
do not require running the application containers or database.

```sh
npm install
npx playwright install chromium
npm run test:e2e
```
