# Main app gaps: addressed

The simulator-observed workflow gaps have been implemented in the main app:

- Cleaners can start tasks and report completion through authenticated task
  endpoints. A cleaner can also report an issue instead of completion.
- Staff sign in with employee email and password. The first administrator is
  bootstrapped from `ADMIN_EMAIL` and `ADMIN_PASSWORD`; managers provision or
  reset cleaner passwords in the app.
- A cleaner sees their own calendar after signing in. Managers can inspect
  cleaner calendars.
- Managers can schedule, reschedule, and cancel tasks. Pending requests can be
  declined. Invalid status transitions and overlapping schedules are rejected.
- Managers have a completion-issue queue and can mark a reported task complete
  or reopen it for the cleaner, with a required resolution note.
- The simulator can use configured cleaner accounts to start tasks, complete
  them, and submit occasional simulated issues for manager review.

Configure `SIMULATOR_CLEANER_CREDENTIALS` in `.env` as a JSON object mapping
cleaner emails to their passwords to enable autonomous cleaner actors.
See [README.md](./README.md) for setup details.

Simulator requests continue to use fictional customer data and real, publicly
listed venue addresses in Helsinki, Espoo, and Vantaa; they do not use private
household addresses.
