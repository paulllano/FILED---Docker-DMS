<p align="center">
  <img src="docs/assets/banner.png" alt="FILED. — Dockerized Document Management System" width="100%">
</p>

<p align="center">
  <b>Every document gets a number, a folder and a history.</b><br>
  A records office in your browser, packed into three Docker containers.
</p>

<p align="center">
  <img alt="Python 3.12" src="https://img.shields.io/badge/python-3.12-1A1A1A?style=flat-square&labelColor=C2410C">
  <img alt="Django 5.2" src="https://img.shields.io/badge/django-5.2-1A1A1A?style=flat-square&labelColor=C2410C">
  <img alt="PostgreSQL 16" src="https://img.shields.io/badge/postgresql-16-1A1A1A?style=flat-square&labelColor=C2410C">
  <img alt="Docker Compose: 3 services" src="https://img.shields.io/badge/docker%20compose-3%20services-1A1A1A?style=flat-square&labelColor=C2410C">
  <img alt="35 tests passing" src="https://img.shields.io/badge/tests-35%20passing-1A1A1A?style=flat-square&labelColor=C2410C">
</p>

<p align="center">
  <a href="#02-quick-start"><b>Quick start</b></a> ·
  <a href="docs/FILED-Documentation.pdf"><b>Documentation (PDF)</b></a> ·
  <a href="docs/FILED-Presentation.pptx"><b>Slides</b></a> ·
  <a href="docs/DESIGN_PATTERN.md"><b>Design patterns</b></a> ·
  <b>Demo video:</b> <i>&lt;add YouTube link&gt;</i>
</p>

---

> **IT 120 — Integrative Programming and Technologies 2** · Final Project, 1st Semester 2026–2027
> Caraga State University · Submitted to **Mr. Joshua Tubo**

### On file: the team

| Record | Member | Desk |
|:--|:--|:--|
| `FL-0001` | **Marianne B. Barbin** | Backend: repositories, services, observers, worker, tests |
| `FL-0002` | **Paul Matthew F. Llano** | Frontend: the records-office interface, CSS, JavaScript, motion |
| `FL-0003` | **Jurls Earl Miguel B. Velasco** | Docker & PostgreSQL: Dockerfile, Compose, volumes, full-text search |

---

<p align="center">
  <img src="screenshots/19-app-records.png" alt="The FILED. records page: folders, the record list and an overview of the archive" width="100%">
</p>

## `01` What it does

**FILED.** is a web-based **Document Management System** dressed as a records office. Every document gets a record number such as `FL-0006`, lives in a folder, and never quietly loses its past.

| | |
|:--|:--|
| **File** | Drop files anywhere on the page, several at once, each with a progress bar. PDF, Word, Excel, PowerPoint, TXT, CSV, images and ZIP, up to 10 MB. |
| **Search inside** | A worker container reads the text inside PDFs and Office files. **PostgreSQL full-text search** ranks the results and highlights the matching passage. |
| **Preview** | First-page thumbnails, quick look with `Space`, and a full text preview with **See more** for Word and PowerPoint files. |
| **Version** | Replacing a file keeps the old one. Earlier versions can be downloaded or restored. |
| **Trash** | Deleting is reversible: **Undo** right away, or restore within 30 days. The worker clears what is older. |
| **Catch duplicates** | A SHA-256 fingerprint spots the same file twice: *"Already on file as FL-0003"*. |
| **Log everything** | Filed, edited, replaced, trashed, restored, read by the worker: every change lands in the activity log. |

<table>
  <tr>
    <td width="50%"><img src="screenshots/21-app-search.png" alt="Searching for late delivery penalty finds a Word contract by the text inside it"><br><sub><b>Search inside files.</b> "late delivery penalty" finds a Word contract by its text.</sub></td>
    <td width="50%"><img src="screenshots/20-app-record.png" alt="A record open with its thumbnail, details, history and activity"><br><sub><b>A record.</b> Thumbnail, stamp, details, version history and activity.</sub></td>
  </tr>
  <tr>
    <td width="50%"><img src="screenshots/25-app-activity.png" alt="The activity log timeline"><br><sub><b>Activity log.</b> Written by an observer, not by the views.</sub></td>
    <td width="50%"><img src="screenshots/26-app-night.png" alt="FILED. in the night theme"><br><sub><b>Night shift.</b> Day and night themes with a slanted wipe between them.</sub></td>
  </tr>
</table>

<details>
<summary><b>The interface, in detail</b></summary>

- Paper and ink: Fraunces, IBM Plex Sans and IBM Plex Mono (bundled, nothing loads from the internet), tilted rubber stamps, folder tabs, slanted ink labels.
- Motion with a purpose:
  - a **FILED!** banner slams across after an upload, and record numbers roll in like a numbering machine;
  - files fly into their folder, *REJECTED* and *ON FILE* stamps hit refused files, and search matches get drawn over with a highlighter;
  - thumbnails "develop" when the worker finishes, the activity timeline draws itself as you scroll, and day/night switches with a slanted wipe.
- Animations follow the device's *reduce motion* setting, and can be switched for FILED. alone: `Ctrl K` → *Turn animations on*.
- Keyboard: `↑` `↓` move · `Space` preview · `E` edit · `Del` trash · `Esc` close · `/` search · `Ctrl K` command palette.
- Folder management, and the Django admin at `/admin/`.

</details>

---

## `02` Quick start

You need **Docker Desktop** (Windows/macOS, WSL 2 backend on Windows) or **Docker Engine** (Linux), with Compose v2. No Python or PostgreSQL install needed.

```bash
# 1. Get the code
git clone https://github.com/paulllano/FILED---Docker-DMS.git
cd FILED---Docker-DMS

# 2. Create your .env (only .env.example is in the repository)
cp .env.example .env              # Windows PowerShell: Copy-Item .env.example .env
#    then open .env and change DJANGO_SECRET_KEY and POSTGRES_PASSWORD

# 3. Build and start all three services
docker compose up --build -d

# 4. Open the records office
#    http://localhost:8000
```

Need a random secret key without installing Python?

```bash
docker run --rm python:3.12-slim python -c "import secrets; print(secrets.token_urlsafe(50))"
```

On first start, `db` comes up healthy, then `web` applies migrations, creates the default folders (Reports, Memos, Contracts, Forms, Receipts) and starts Gunicorn, and only then does `worker` start.

```text
$ docker compose ps
NAME              STATUS
docman-worker-1   Up 20 seconds
docman_db         Up 40 seconds (healthy)
docman_web        Up 30 seconds (healthy)
```

Check the wiring at **http://localhost:8000/health/**:

```json
{"status": "ok",
 "database": {"engine": "postgresql", "name": "docman", "host": "db", "connected": true},
 "documents_stored": 0,
 "queue": {"workers": ["4f2cbcd2f136"], "queued": 0, "running": 0, "done": 0, "failed": 0}}
```

**Admin (optional):** uncomment the `DJANGO_SUPERUSER_*` lines in `.env` and run `docker compose up -d`, or run `docker compose exec web python manage.py createsuperuser`, then sign in at http://localhost:8000/admin/.

**Stop:** `docker compose down` keeps your data in the volumes. `docker compose down -v` deletes it too.

---

## `03` Architecture

The brief's flow is **browser → web container → database container**. FILED. adds a **worker** that runs the same image.

```mermaid
%%{init: {"theme":"base","themeVariables":{"fontFamily":"IBM Plex Sans, Arial, sans-serif","primaryColor":"#FBF9F4","primaryTextColor":"#1A1A1A","primaryBorderColor":"#1A1A1A","lineColor":"#C2410C","clusterBkg":"#F4F1EA","clusterBorder":"#807A70","edgeLabelBackground":"#F4F1EA"}}}%%
flowchart LR
  B["Web browser<br/>localhost:8000"]
  subgraph net ["Docker Compose · network: backend"]
    W["<b>web</b> · docman_web<br/>Django + Gunicorn :8000"]
    K["<b>worker</b> · docman-worker-1…n<br/>text extraction, thumbnails"]
    D[("<b>db</b> · docman_db<br/>PostgreSQL 16 :5432")]
    M[/"media_data volume"/]
    P[/"postgres_data volume"/]
  end
  B -- "port 8000:8000" --> W
  W -- "db:5432" --> D
  K -- "db:5432" --> D
  W --- M
  K --- M
  D --- P
  classDef ink fill:#1A1A1A,color:#F4F1EA,stroke:#1A1A1A
  classDef vol fill:#F6DCCB,color:#A3360A,stroke:#C2410C
  class W,K ink
  class M,P vol
```

| Service | Container | Image | Port | Volume | Job |
|:--|:--|:--|:--|:--|:--|
| `db` | `docman_db` | `postgres:16-alpine` | internal only | `postgres_data` → `/var/lib/postgresql/data` | Database and the job queue |
| `web` | `docman_web` | built from `Dockerfile` → `docman-web` | `8000` → `8000` | `media_data` → `/app/media` | Django application |
| `worker` | `docman-worker-1…n` | the same `docman-web`, another command | none | `media_data` (shared with web) | Background processing |

- Only the web container publishes a port. The database is reachable only inside the network, by its service name `db`.
- Web writes uploads to `media_data`; the worker reads them from the same volume and writes thumbnails back.
- Healthchecks enforce the order: `db` passes `pg_isready` → `web` migrates and answers `/health/` → `worker` starts.
- The queue is a PostgreSQL table claimed with `SELECT … FOR UPDATE SKIP LOCKED`, so `docker compose up -d --scale worker=3` never runs a job twice.
- Stop the worker and nothing breaks: uploads wait in the queue (*worker offline · 2 waiting*) and are processed when it returns.

---

## `04` Design patterns

### Repository, the main pattern

> **Every database query lives in one file.** Views call services, services depend only on repository interfaces, and only `repositories.py` talks to the ORM and the file storage.

```mermaid
%%{init: {"theme":"base","themeVariables":{"fontFamily":"IBM Plex Sans, Arial, sans-serif","primaryColor":"#FBF9F4","primaryTextColor":"#1A1A1A","primaryBorderColor":"#1A1A1A","lineColor":"#C2410C"}}}%%
classDiagram
  direction TB
  class DocumentService {
    +upload_document()
    +update_document()
    +delete_document()
    +restore_document()
    +purge_document()
  }
  class DocumentRepository {
    <<interface>>
    +get_by_id()
    +search()
    +find_by_checksum()
    +add()
    +replace_file()
    +trash()
    +restore()
    +purge()
  }
  class DjangoDocumentRepository {
    Django ORM + file storage
  }
  class PostgresDocumentRepository {
    full-text search + ranking
  }
  class InMemoryDocumentRepository {
    tests, no database
  }
  DocumentService --> DocumentRepository : depends on
  DocumentRepository <|.. DjangoDocumentRepository
  DjangoDocumentRepository <|-- PostgresDocumentRepository
  DocumentRepository <|.. InMemoryDocumentRepository
```

**The proof:** PostgreSQL full-text search was added *after* the system worked, as **one new class** plus a three-line factory (`document_repository()`). No service, view or template changed. And the business rules are tested on in-memory repositories inside `SimpleTestCase`, which forbids database access.

### Observer, the supporting pattern

After every change the service **publishes an event** and never learns who listens:

```mermaid
%%{init: {"theme":"base","themeVariables":{"fontFamily":"IBM Plex Sans, Arial, sans-serif","primaryColor":"#FBF9F4","primaryTextColor":"#1A1A1A","primaryBorderColor":"#1A1A1A","lineColor":"#C2410C"}}}%%
flowchart LR
  S["DocumentService"] -- "publish(event)" --> E{{"EventBus"}}
  E --> A["ActivityLogger<br/>writes the activity log"]
  E --> Q["ProcessingScheduler<br/>queues a job for the worker"]
  classDef ink fill:#1A1A1A,color:#F4F1EA,stroke:#1A1A1A
  classDef wash fill:#F6DCCB,color:#1A1A1A,stroke:#C2410C
  class S ink
  class E wash
```

Purpose, rationale, code walkthrough, diagrams, benefits and limitations: **[docs/DESIGN_PATTERN.md](docs/DESIGN_PATTERN.md)** and chapter 5 of the [PDF](docs/FILED-Documentation.pdf).

---

## `05` Configuration

All settings come from environment variables. Secrets live in `.env`, which is in `.gitignore` and `.dockerignore`: **no passwords or secret keys are stored in this repository.**

| Variable | Default (`.env.example`) | Used by | What it does |
|:--|:--|:--|:--|
| `DJANGO_SECRET_KEY` | `change-me-…` | web, worker | Django's cryptographic key (**change it**) |
| `DJANGO_DEBUG` | `0` | web, worker | `1` shows debug pages; keep `0` for deployment |
| `DJANGO_ALLOWED_HOSTS` | `localhost,127.0.0.1,0.0.0.0` | web | Hostnames the app answers to |
| `MAX_UPLOAD_SIZE_MB` | `10` | web | Upload size limit |
| `POSTGRES_DB` | `docman` | web, worker, db | Database name |
| `POSTGRES_USER` | `docman_user` | web, worker, db | Database user |
| `POSTGRES_PASSWORD` | `change-me-…` | web, worker, db | Database password (**change it**) |
| `WEB_PORT` | `8000` | compose | Host port mapped to container port 8000 |
| `DJANGO_SUPERUSER_USERNAME` / `_EMAIL` / `_PASSWORD` | *(commented out)* | web | Optional auto-created admin |

Set in `compose.yaml` because they describe the setup, not secrets: `POSTGRES_HOST=db`, `POSTGRES_PORT=5432`, and `RUN_MIGRATIONS` (`1` for web, `0` for worker, so only one container migrates).

---

## `06` Docker cheat sheet

<details open>
<summary><b>Docker Compose (the whole application)</b></summary>

| Purpose | Command |
|:--|:--|
| Build and start all services | `docker compose up --build -d` |
| List the services | `docker compose ps` |
| Follow the logs | `docker compose logs -f` |
| Watch the worker read files | `docker compose logs -f worker` |
| Run three workers | `docker compose up -d --scale worker=3` |
| Stop / start only the worker | `docker compose stop worker` / `docker compose start worker` |
| Run the tests in the web container | `docker compose exec web python manage.py test` |
| Open the database shell | `docker compose exec db psql -U docman_user -d docman` |
| See the job queue | `docker compose exec db psql -U docman_user -d docman -c "select id, document_id, state, worker from documents_job order by id desc limit 10;"` |
| Stop and remove containers (keep data) | `docker compose down` |

</details>

<details>
<summary><b>Image and container lifecycle</b></summary>

| Purpose | Command |
|:--|:--|
| Build the image | `docker build -t docman-web .` |
| List images | `docker images` |
| Running / all containers | `docker ps` / `docker ps -a` |
| View logs | `docker logs docman_web` |
| Inspect a container | `docker inspect docman_web` |
| Show port mapping | `docker port docman_web` |
| Stop / start a container | `docker stop docman_web` / `docker start docman_web` |
| Remove a container (stopped first) | `docker rm docman_web` |
| List / inspect volumes | `docker volume ls` / `docker volume inspect docman_media_data` |
| List / inspect the network | `docker network ls` / `docker network inspect docman_backend` |

</details>

<details>
<summary><b>Running the web image alone (single container)</b></summary>

Without the `POSTGRES_*` variables the app falls back to a built-in SQLite file, so the image also runs with plain `docker run`:

```bash
docker build -t docman-web .
docker run -d --name docman_solo -p 8001:8000 docman-web
# open http://localhost:8001: the sidebar shows "sqlite @ local file" and "worker offline"
docker stop docman_solo && docker rm docman_solo
```

</details>

---

## `07` Tests and checks

```bash
docker compose exec web python manage.py test
```

```text
Found 35 test(s).
Ran 35 tests in 1.088s
OK
```

- **Service tests (no database):** `DocumentService` on in-memory repositories and an in-memory event bus: validation, duplicates, versions, trash, expiry, published events and observer reactions.
- **Extraction tests:** PDF text, page count and thumbnail; Word text; plain text; HTML-safe search snippets.
- **Integration tests:** real views → services → repositories → PostgreSQL → observers → worker: the full file / search / download / edit / trash / restore / purge cycle, duplicate warnings, versions, the worker processing a job, search inside a Word file, unreadable files, 404 and the health check.

**Data persistence check:** file a document → `docker compose down` (removes all three containers) → `docker compose up -d` → refresh. Everything is still there, because it lives in the `postgres_data` and `media_data` volumes, not in the containers.

---

## `08` Inside the archive

<details>
<summary><b>Project structure</b></summary>

```text
.
├── compose.yaml               # 3 services (db, web, worker), volumes, network, healthchecks
├── Dockerfile                 # one image, used by web and worker
├── entrypoint.sh              # startup: migrate + seed (web only) → exec the command
├── requirements.txt
├── .env.example               # template for environment variables (copy to .env)
├── manage.py
├── docman/                    # Django project configuration (settings read from env vars)
├── documents/                 # the Document Management app
│   ├── models.py              # Category, Document, DocumentVersion, Activity, Job, WorkerHeartbeat
│   ├── repositories.py        # ★ Repository pattern: interfaces + Django / PostgreSQL implementations
│   ├── events.py              # ★ Observer pattern: Event, EventBus
│   ├── observers.py           # ★ ActivityLogger, ProcessingScheduler
│   ├── services.py            # business rules: upload, duplicates, versions, trash, queue status
│   ├── processing.py          # text extraction + thumbnails (run by the worker)
│   ├── views.py               # HTTP layer: calls services only
│   ├── tests.py               # in-memory repositories + integration tests
│   ├── management/commands/   # run_worker (the worker's main loop), seed_categories
│   └── templates/documents/   # records (3 panes), pane partials, upload/edit, trash, activity, folders
├── templates/                 # base layout, 404, SVG icon set
├── static/
│   ├── css/archive.css        # the records-office design and all animations
│   ├── js/app.js              # selection, keyboard, quick look, palette, drop queue, live status
│   ├── img/mark.svg           # the FILED. logo mark
│   └── fonts/                 # Fraunces, IBM Plex (SIL Open Font License)
├── docs/
│   ├── FILED-Documentation.pdf    # the project documentation
│   ├── FILED-Presentation.pptx    # the presentation slides
│   ├── DESIGN_PATTERN.md          # design pattern write-up
│   ├── GUIDE.md                   # group guide: demo script, screenshot list
│   └── documentation/             # HTML source of the PDF
└── screenshots/               # app screenshots used here and in the PDF
```

</details>

<details>
<summary><b>Routes</b></summary>

| URL | Page |
|:--|:--|
| `/` | Records: folders, record list, archive overview |
| `/?folder=<id>&q=<words>&sort=<key>` | Filter, full-text search, sort (`relevance`, `newest`, `oldest`, `title`, `size`) |
| `/documents/<id>/` | Same page with record `<id>` open |
| `/documents/upload/` | Upload form with progress bar and duplicate check |
| `/documents/<id>/edit/` | Edit details or replace the file (keeps the old version) |
| `/documents/<id>/delete/` · `/restore/` · `/purge/` | Trash · restore · remove for good (POST) |
| `/documents/<id>/preview/` · `/download/` · `/thumbnail/` | Inline preview · download with original name · thumbnail |
| `/documents/<id>/versions/<n>/download/` · `/restore/` | Earlier version: download · make current (POST) |
| `/trash/` · `/trash/empty/` | The trash · empty it (POST) |
| `/activity/` | Activity log for the whole archive |
| `/categories/` | Manage folders |
| `/health/` | JSON: database connection and worker queue (also the Docker healthcheck) |
| `/admin/` | Django admin |

</details>

<details>
<summary><b>Troubleshooting</b></summary>

| Problem | Fix |
|:--|:--|
| `required variable POSTGRES_DB is missing a value` | Create `.env` from `.env.example` (quick start, step 2). |
| `Bind for 0.0.0.0:8000 failed: port is already allocated` | Set `WEB_PORT=8080` in `.env`, run `docker compose up -d`, open http://localhost:8080. |
| `error during connect … is the docker daemon running?` | Start Docker Desktop and wait for *Engine running*. |
| `exec ./entrypoint.sh: no such file or directory` | Windows line endings. The Dockerfile strips them; rebuild with `docker compose build --no-cache`. |
| Records stay on *PROCESSING* | The worker isn't running: `docker compose ps`, `docker compose logs worker`, `docker compose start worker`. |
| `Bad Request (400)` | The hostname isn't in `DJANGO_ALLOWED_HOSTS`. Add it to `.env`. |
| DB login fails after changing `POSTGRES_PASSWORD` | PostgreSQL keeps the first password. Reset with `docker compose down -v` (**deletes data**), then `up -d`. |
| No animations at all | The device asks for reduced motion (Windows: *Accessibility → Visual effects → Animation effects*). Turn it on, or `Ctrl K` → *Turn animations on*. |
| A completely fresh start | `docker compose down -v --rmi local`, then `docker compose up --build -d` |

</details>

---

<p align="center">
  <img src="static/img/mark.svg" alt="FILED. logo" width="44"><br>
  <sub><b>FILED.</b> · Barbin · Llano · Velasco · IT 120 Final Project · Caraga State University · December 2026</sub>
</p>
