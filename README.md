# Full Stack FastAPI Template

[![Test Docker Compose](../../actions/workflows/test-docker-compose.yml/badge.svg)](../../actions/workflows/test-docker-compose.yml)
[![Test Backend](../../actions/workflows/test-backend.yml/badge.svg)](../../actions/workflows/test-backend.yml)

## User Roles

Every user has one role: `admin`, `manager` or `member`. The role replaces the old `is_superuser` flag. The backend enforces access. The frontend only hides what a role can't use and shows a "Not authorized" page.

### Access Matrix

| Action                                         | Admin | Manager | Member |
| ---------------------------------------------- | :---: | :-----: | :----: |
| View and update own profile, change password   |  yes  |   yes   |  yes   |
| Delete own account                             |  no   |   yes   |  yes   |
| Own items (create, view, edit, delete)         |  yes  |   yes   |  yes   |
| Other users' items                             |  yes  |   no    |   no   |
| View users (`GET /users/`, `GET /users/{id}`)  |  yes  |   yes   |   no   |
| Create, edit, delete users; change roles       |  yes  |   no    |   no   |
| View metrics (`GET /metrics/`)                 |  yes  |   yes   |   no   |

The role checks live in `backend/app/api/deps.py` (`require_role`, `require_admin`, `require_admin_or_manager`). The user row is loaded from the database on every request, so a role change applies at once, even to tokens that were already issued. An admin can't change their own role or deactivate themselves.

### 401 vs 403

- **401 Not authenticated**: no token, an invalid or expired token, or a deleted or inactive user. The frontend logs the user out and goes to `/login`.
- **403 Not allowed**: logged in, but the role isn't allowed. The frontend keeps the user logged in. It shows a "Not authorized" page on `/admin` and `/metrics`, or an error toast for an action.

### API Change

`is_superuser` is removed from `UserPublic`, `UserCreate` and `UserUpdate`, and `role` replaces it. API clients must send and read `role`. The frontend client in `frontend/src/client` is regenerated with `scripts/generate-client.sh`.

### Frontend

- `/admin` (users) and `/metrics` are guarded for admin and manager in the route's `beforeLoad`, so typing the URL directly is covered too. A member sees the "Not authorized" page and stays on the same URL.
- A manager sees the users list read-only: no "Add User" button and no edit or delete menu.
- A member sees no Admin or Metrics links in the sidebar.
- The user forms have a Role select instead of the "Is superuser?" checkbox.
- The role helpers are in `frontend/src/lib/roles.ts`.

### Demo Users

To try each role locally, start the stack, create the database tables and the first superuser, and then seed the demo users:

```bash
docker compose up -d --build --wait backend
docker compose run --rm backend bash scripts/prestart.sh
docker compose exec backend python -m app.seed_demo_users
```

`prestart.sh` runs the migrations (`alembic upgrade head`) and creates `FIRST_SUPERUSER`. No service runs it at startup, so on a new database the seed script fails with `relation "user" does not exist` until you run it. `--build` matters because the backend image contains the built frontend. Then open <http://localhost:8000>.

| Email                      | Role    | Password            |
| -------------------------- | ------- | ------------------- |
| `demo-admin@example.com`   | admin   | `demo-password-123` |
| `demo-manager@example.com` | manager | `demo-password-123` |
| `demo-member@example.com`  | member  | `demo-password-123` |

The password is a fixed demo value, not a secret. The script:

- runs only when `FASTAPI_ENV=development` (the local `.env` / `compose.override.yml` default) and exits with an error otherwise;
- is safe to re-run: existing emails are skipped, never updated, and `FIRST_SUPERUSER` is never changed.

### Running the Backend Tests

The root `scripts/test.sh` from upstream doesn't work here, for two reasons. The backend image doesn't contain `backend/tests/`. The script also runs `docker compose down -v`, which deletes the default `app-db-data` volume. Run the tests in a separate Compose project with the tests mounted:

```bash
COMPOSE_PROJECT_NAME=et-test docker compose build backend
COMPOSE_PROJECT_NAME=et-test docker compose run --rm \
  -v "$PWD/backend/tests:/app/backend/tests" backend \
  bash -c 'bash scripts/prestart.sh && bash scripts/tests-start.sh'
COMPOSE_PROJECT_NAME=et-test docker compose down -v --remove-orphans   # only the et-test volumes
```

`run` starts only the backend's dependency, the database, and no published port, so it works next to a running dev stack. Keep `COMPOSE_PROJECT_NAME=et-test` on every line. Without it, `down -v` deletes the dev database.

### Concurrent Edits

Two people can edit the same user at once, for example two admins, or an admin and the user. A save made from an older copy of the user must never overwrite a newer change ("lost update"). Each user carries two version numbers, both in `UserPublic`:

| Version | Guards | Increased by |
| --- | --- | --- |
| `access_version` | `role`, `is_active` | an admin edit of those fields |
| `profile_version` | `email`, `full_name`, password | every write of those fields: admin edit, `PATCH /users/me`, `PATCH /users/me/password`, password reset |

- **Admin `PATCH /users/{id}`**: send `expected_access_version` when changing `role` or `is_active`, and `expected_profile_version` when changing `email`, `full_name` or `password` (each is required only for its own group; a missing one is a 422).
- **`PATCH /users/me`**: send `expected_profile_version` with any change. An empty body writes nothing.
- **`PATCH /users/me/password`**: no client version. The server uses the version it loaded with the request, so a password change can't overwrite an admin reset that lands in the meantime.
- **Password reset**: increases `profile_version` without a check (the user acts on purpose with a valid token).
- **Login rehash**: updates the stored hash only if it is still the one that was checked, and doesn't change any version.

Every check and write is one `UPDATE ... WHERE id = ... AND <version> = ...`, so two saves can't both pass. If no row matches, nothing is written and the API returns 409 "This user was changed by someone else. Reload." Expected versions above 2^31 - 1 are a 422. The edit dialog and the profile form send only the fields that changed since the form was opened, and on a 409 show the message with a Reload button.

Because the two groups are separate, a member who keeps editing their own profile can't stop an admin from demoting or deactivating them.

Migrations: `c4f8a2d61e93` adds `version`; `e7b2d4f1a8c3` renames it to `access_version` and adds `profile_version` (default 1). Both only change the table definition and are safe on a populated database. The tests are in `backend/tests/api/routes/test_concurrent_edits.py`.

### Known Limits

- **Admins still see the "Danger zone" tab** in Settings. This is upstream behavior, and the frontend wasn't changed. The backend returns 403 ("Admins are not allowed to delete themselves"), and the user sees it as an error toast without being logged out.
- **Deploying the migration**: migration `b7e3c1a9d2f4` maps `is_superuser` to `admin` or `member`, checks the counts, and then drops `is_superuser`. Old code that still reads `is_superuser` must not run during or after the migration, so stop the old backend before you run `prestart.sh`. If the counts don't match, the migration rolls back and `is_superuser` is kept. A downgrade maps `admin` back to `is_superuser`, and managers become regular users.
- **Deploying the version migrations**: old backend code reads `version`, so stop the old backend before running `prestart.sh`, as for the role migration.
- **Profile edits can still conflict**: a user who keeps editing their own name or email can make an admin's edits of *those* fields return 409. Access changes (role, active status) can't be blocked this way. Checking each field separately would remove this but adds complexity.
- **Same-email race**: two saves that set the same new email at the same moment can return a 500 from the database's unique constraint instead of a 409. This was already true before the concurrent-edits work.
- **No e2e test for the manager role**: the private API used by the Playwright helpers can't set a role. The manager was checked by hand with `demo-manager@example.com`.

## Technology Stack and Features

- ⚡ [**FastAPI**](https://fastapi.tiangolo.com) for the Python backend API.
  - 🧰 [SQLModel](https://sqlmodel.tiangolo.com) for the Python SQL database interactions (ORM).
  - 🔍 [Pydantic](https://docs.pydantic.dev), used by FastAPI, for the data validation and settings management.
  - 💾 [PostgreSQL](https://www.postgresql.org) as the SQL database.
- 🚀 [React](https://react.dev) for the frontend.
  - 🧩 Built into the backend application and served by FastAPI on the same domain as the API.
  - 💃 Using TypeScript, hooks, [Vite](https://vitejs.dev), and other parts of a modern frontend stack.
  - 🎨 [Tailwind CSS](https://tailwindcss.com) and [shadcn/ui](https://ui.shadcn.com) for the frontend components.
  - 🤖 An automatically generated frontend client.
  - 🧪 [Playwright](https://playwright.dev) for end-to-end testing.
  - 🦇 Dark mode support.
- ☁️ [FastAPI Cloud](https://fastapicloud.com) for deployment.
- 🐋 [Docker Compose](https://www.docker.com) for local services and self-hosted deployment.
  - 📞 [Traefik](https://traefik.io) as a reverse proxy with automatic HTTPS.
- 🔒 Secure password hashing by default.
- 🔑 JWT (JSON Web Token) authentication.
- 📫 Email-based password recovery.
- ✉️ [React Email](https://react.email) for email templates.
- 📬 [Mailpit](https://mailpit.axllent.org) for local email testing during development.
- ✅ Tests with [Pytest](https://pytest.org).
- 🏭 CI (continuous integration) and CD (continuous deployment) based on GitHub Actions.

### Dashboard Login

![Dashboard login screenshot](img/login.png)

### Dashboard - Admin

![Admin dashboard screenshot](img/dashboard.png)

### Dashboard - Items

![Items dashboard screenshot](img/dashboard-items.png)

### Dashboard - Dark Mode

![Dark mode dashboard screenshot](img/dashboard-dark.png)

### React Email Templates

![Email templates screenshot](img/react-email.png)

### Mailpit - Local Email Testing

![Mailpit screenshot](img/mailpit.png)

### Interactive API Documentation

![API docs](img/docs.png)

## How to Use It

Click the **Use this template** button at the top of this page to create a new repository.

## Backend Development

Backend docs: [backend/README.md](./backend/README.md).

## Frontend Development

Frontend docs: [frontend/README.md](./frontend/README.md).

## Deployment

FastAPI Cloud deployment: [deployment.md](./deployment.md).

Self-hosted deployment with Docker Compose: [deployment-docker-compose.md](./deployment-docker-compose.md).

## Development

General development docs: [development.md](./development.md).

This includes the local FastAPI and Vite workflow, Docker Compose services, `.env` configuration, and more.

## Release Notes

Check the file [release-notes.md](./release-notes.md).

## License

The Full Stack FastAPI Template is licensed under the terms of the MIT license.
