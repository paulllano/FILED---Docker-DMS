# Group Guide — FILED. Final Project

How to set up, demo, document and submit the project. **Deadline: December 20, 2026.**

Contents
1. [Set up Docker on Windows](#1-set-up-docker-on-windows)
2. [First run and checks](#2-first-run-and-checks)
3. [Demo video script (maps to all 17 requirements)](#3-demo-video-script)
4. [Screenshot checklist](#4-screenshot-checklist)
5. [PDF documentation outline](#5-pdf-documentation-outline)
6. [Push to GitHub](#6-push-to-github)
7. [Final submission checklist](#7-final-submission-checklist)
8. [Concepts every member should be able to explain](#8-concepts-every-member-should-be-able-to-explain)

---

## 1. Set up Docker on Windows

1. Install **Docker Desktop**: https://www.docker.com/products/docker-desktop/
2. During setup keep **"Use WSL 2 instead of Hyper-V"** checked. If asked, run `wsl --install` in an admin PowerShell and restart.
3. Open Docker Desktop and wait for **"Engine running"** (bottom-left).
4. In PowerShell, check:
   ```powershell
   docker --version
   docker compose version
   docker run --rm hello-world
   ```

**Every member** should do this and run the project on their own laptop at least once (brief, Section IX #12 and #13).

## 2. First run and checks

From the project folder:

```powershell
Copy-Item .env.example .env
notepad .env        # change DJANGO_SECRET_KEY and POSTGRES_PASSWORD
docker compose up --build -d
docker compose ps   # docman_db (healthy), docman_web (healthy), docman-worker-1 (up)
```

Open http://localhost:8000 and check that everything works:

- [ ] First visit: a red slash opens the page, then the record rows deal in one by one
- [ ] Sidebar, bottom left: **postgresql @ db · live** and **worker ×1 · idle**
- [ ] **Drop files:** drag 2–3 files anywhere onto the page. A filing queue appears with a progress bar per file, the new rows get a red *FILED* stamp, and each shows *reading…* until the worker finishes. Then the thumbnail appears without a reload.
- [ ] **Duplicate:** drop the same file again. The queue says *already FL-00xx*. On the upload form you get an "Already on file" card with *Open FL-00xx* and *File it anyway*.
- [ ] Rejected type: drop a `.exe` (rename any file) and a red toast says it's not allowed
- [ ] Click a row: the record opens in the right pane with a slanted wipe. `↑`/`↓` moves through records, and the red marker slides along.
- [ ] **Space** opens quick look (PDF, image, text). **Esc** closes it.
- [ ] Record pane tabs: **Details**, **History** (versions), **Activity**
- [ ] **Search inside files:** search for a word that only appears *inside* a PDF or Word file (not in its title). The record is found and the matching passage is shown with the word highlighted.
- [ ] **Edit** → replace the file with a different one → the History tab shows *v1* with Download / Restore buttons, and the stamp says *REV. 2*
- [ ] Restore v1 → it becomes v3, and the old files are all still kept
- [ ] **Trash:** press `Del` (or the Trash button), confirm, and the row is tossed out. Click **Undo** in the toast and it comes back.
- [ ] Trash page (sidebar → Trash): the drawer slides in, showing *days left* per record, Restore, Remove for good, Empty trash
- [ ] Activity log page: every action above is listed, grouped by day, with the worker's container ID on the "Read by the worker" lines
- [ ] `Ctrl K` opens the command palette (records, folders, pages)
- [ ] Moon/sun button switches day/night
- [ ] Folders page: add one, remove one
- [ ] http://localhost:8000/health/ shows `"engine": "postgresql"`, `"connected": true` and a `"queue"` with one worker
- [ ] `docker compose exec web python manage.py test` → `Ran 35 tests ... OK`

Before recording, load **realistic sample data**: 8–12 documents across folders (a multi-page PDF report, a DOCX memo, an XLSX budget, a PPTX slide deck, a PNG scan, a TXT note). Text-heavy PDFs and Word files make the "search inside files" demo work. An empty system looks weak on video.

---

## 3. Demo video script

Target length **14–20 minutes**. Split it among **all members**, since the brief requires everyone to participate. The suggested split is below; the numbers in brackets are the requirement numbers from Section VI of the brief.

**Before recording, check the animations are on.** If Windows *Animation effects* is off (*Settings → Accessibility → Visual effects*), browsers ask websites to reduce motion and FILED. stays still. Turn it on, or press `Ctrl K` in FILED. and choose *Turn animations on*.

**Recording tips:** use OBS Studio or the Xbox Game Bar (Win + G). Set the terminal font to 16–18 pt and zoom VS Code/the browser to 125%. Run `docker compose down -v` before recording if you want to show a clean first build. Arrange the screen so the browser and a terminal running `docker compose logs -f worker` are side by side for the worker demos.

### Part A — System and design patterns (Member 1, ~7 min)

| # | Show | Say (talking points) |
|---|---|---|
| [1] | Browser at http://localhost:8000. Tour: drop 3 files → filing queue → *FILED* stamps → *reading…* turns into thumbnails. Open a record (pane wipe), keyboard ↑/↓, Space quick look, the History and Activity tabs. Search for a word inside a PDF and show the highlighted snippet. Duplicate upload warning. Trash → Undo. Trash page. Activity log. Night mode. | "FILED. is a document management system laid out like a records office. Every document gets a record number, keeps every version, and is searchable down to the text inside the file…" |
| [2] | README section "Software Design Patterns" | "Our main pattern is the **Repository Pattern**. We also use the **Observer Pattern** for reacting to changes." |
| [3] | Slide | Purpose: separates data access from business logic. Why it fits: each record has a DB row, a file, old versions and a thumbnail, plus search, trash and duplicate rules (use the table in DESIGN_PATTERN.md §A3). |
| [4] | Class diagram (DESIGN_PATTERN.md §A6, exported from mermaid.live) | View → Service → Repository interface → Django / **Postgres** / In-memory implementation → PostgreSQL and the volume |
| [5] | VS Code: `repositories.py` (the `DocumentRepository` interface, then `DjangoDocumentRepository.replace_file` and `purge`), `PostgresDocumentRepository.search` and the `document_repository()` factory. Then `services.py` (`__init__`, `upload_document` with the duplicate check), then `views.py` (`document_delete`). | "The view only calls the service; the service only talks to interfaces; every ORM query is in this one file." Press **Ctrl+Shift+F**, search `.objects.` and show it only appears in `repositories.py` (and tests and migrations). "Full-text search was added later as **one new class**; nothing else changed." |
| [6] | Replace a file on a record and show the History tab, then point at `replace_file`. Show `tests.py` `InMemoryDocumentRepository` and run `docker compose exec web python manage.py test documents.tests.DocumentServiceTests -v 2` | "The same service runs on a dictionary with no database. That's the pattern working." |
| [6b] | `events.py` (EventBus), `observers.py` (ActivityLogger, ProcessingScheduler), and `_publish` in `services.py`. Then the sequence diagram (DESIGN_PATTERN.md §B6). | "The service only announces *what happened*. The activity log and the worker queue are observers. The service doesn't know they exist." Show `test_a_new_observer_needs_no_service_change`. |
| [7] | Slide: benefits and limitations (DESIGN_PATTERN.md §A7 and §B7) | Organization, maintainability (search swapped in one class), testability, flexibility; extra indirection, interfaces to keep in sync. |

### Part B — Docker implementation (Members 2 and 3, ~10 min)

| # | Show | Commands / talking points |
|---|---|---|
| [8] | Slide | Containerization: packaging the app with its runtime and dependencies into an isolated, portable unit that shares the host kernel. See §8 below. |
| [9] | VS Code: `Dockerfile`, then `entrypoint.sh` | Base image `python:3.12-slim` → ENV → WORKDIR → copy requirements first (layer caching) → copy code → collectstatic + non-root user → EXPOSE 8000 → ENTRYPOINT → CMD gunicorn. In `entrypoint.sh`, `RUN_MIGRATIONS` means only the web container migrates. |
| [10] | Terminal | `docker --version` · `docker compose version` · `docker build -t docman-web .` · `docker images` |
| [11] | VS Code: `compose.yaml` and `.env.example`, then terminal | **Three services**: `db`, `web`, `worker`. Point out: the **same image** runs web and worker with a different `command`; healthchecks + `depends_on: condition: service_healthy` set the start order (db → web → worker); env_file; ports only on web; both app containers share `media_data`; the `backend` network. Run `docker compose up --build -d`. |
| [12] | Terminal | `docker compose ps` · `docker ps` · `docker ps -a` |
| [13] | Terminal and browser | `docker port docman_web` → `8000/tcp -> 0.0.0.0:8000`. Open http://localhost:8000. The *served by* container ID in the sidebar matches the CONTAINER ID column of `docker ps`. *Optional:* set `WEB_PORT=8080` in `.env`, run `docker compose up -d` and open :8080. |
| [14] | Terminal and browser | `docker volume ls` · `docker volume inspect docman_postgres_data`. **Persistence test:** note the records, versions and thumbnails on screen, run `docker compose down` (`docker ps -a` shows nothing), run `docker compose up -d`, refresh: everything is still there. |
| [15] | Terminal | Lifecycle on the web container:<br>`docker logs docman_web`<br>`docker inspect docman_web` (or `docker inspect -f "{{.State.Status}} {{.NetworkSettings.Networks}}" docman_web`)<br>`docker stop docman_web` → refresh the browser (site down) → `docker ps -a` (Exited)<br>`docker start docman_web` → site back<br>`docker stop docman_web` · `docker rm docman_web` · `docker ps -a` (gone) → `docker compose up -d` (recreated, data intact)<br>Single container: `docker run -d --name docman_solo -p 8001:8000 docman-web` → open :8001 (the sidebar says SQLite and worker offline) → `docker stop docman_solo` · `docker rm docman_solo` |
| [15b] | Terminal + browser side by side. **This is the best demo; rehearse it.** | **Worker lifecycle:**<br>1. `docker compose logs -f worker` in one terminal, then drop a PDF in the browser. The log prints `[4f2c…] FL-0009 processed: 7 pages, 1,204 words, thumbnail made`, and the thumbnail appears in the browser.<br>2. `docker compose stop worker` (the log shows *stop signal received, finishing the current job*). Within about 15 seconds (the heartbeat timeout) the sidebar says **worker offline**. Drop two more files: they stay on *reading…* and the sidebar says *2 waiting*. The website still works.<br>3. `docker compose start worker`. The queue drains and the thumbnails pop in.<br>4. `docker compose up -d --scale worker=3`, then `docker compose ps` shows three workers. `/health/` lists three. Drop 5 files and show in the logs that different workers took different files (`SELECT … FOR UPDATE SKIP LOCKED`).<br>5. `docker compose up -d --scale worker=1` |
| [16] | Terminal and browser | http://localhost:8000/health/ (`postgresql`, host `db`, connected, queue).<br>`docker compose exec db psql -U docman_user -d docman -c "SELECT id, title, status, page_count FROM documents_document;"`. Upload a document in the browser and run it again: the new row appears.<br>`docker compose exec db psql -U docman_user -d docman -c "SELECT id, document_id, state, worker FROM documents_job ORDER BY id DESC LIMIT 5;"` shows the job queue and which worker took each job.<br>**Live link demo:** run `docker stop docman_db`. Within a few seconds the sidebar turns red (*unreachable*). Run `docker start docman_db` and it is green again.<br>`docker network inspect docman_backend` shows all three containers on the same network. |
| [17] | Slide | Advantages and limitations (see §8). Close with `docker compose logs` and `docker compose down`. |

---

## 4. Screenshot checklist

Save these in a `screenshots/` folder (and use them in the PDF). Use the filenames below so they're easy to find.

| File | What it shows |
|---|---|
| `01-docker-version.png` | `docker --version` and `docker compose version` |
| `02-docker-build.png` | `docker build -t docman-web .` finishing successfully |
| `03-docker-images.png` | `docker images` listing `docman-web` and `postgres` |
| `04-compose-up.png` | `docker compose up --build -d`: db and web *Healthy*, worker *Started* |
| `05-compose-ps.png` | `docker compose ps` showing 3 services, ports `0.0.0.0:8000->8000/tcp` on web only |
| `06-port-mapping.png` | `docker port docman_web` + browser at localhost:8000 |
| `07-volumes.png` | `docker volume ls` + `docker volume inspect docman_postgres_data` |
| `08-persistence.png` | Records still listed after `down` / `up` |
| `09-logs.png` | `docker logs docman_web` (migrations + gunicorn start) |
| `10-inspect.png` | `docker inspect docman_web` (mounts / network section) |
| `11-stop-start-rm.png` | stop → `ps -a` Exited → start → rm |
| `12-health.png` | `/health/` JSON: postgresql connected + queue with a worker |
| `13-psql-query.png` | `psql` SELECT showing document rows and the job queue |
| `14-network.png` | `docker network inspect docman_backend` with 3 containers |
| `15-tests.png` | `python manage.py test` → 35 tests OK |
| `16-worker-logs.png` | `docker compose logs worker` with "processed: N pages, N words, thumbnail made" lines |
| `17-worker-offline.png` | Sidebar "worker offline · 2 waiting" after `docker compose stop worker` |
| `18-worker-scale.png` | `docker compose ps` after `--scale worker=3` |
| `19-app-records.png` | Records page: folders, record list with thumbnails, overview pane |
| `20-app-record.png` | A record open in the pane (PDF thumbnail, stamps, details) |
| `21-app-search.png` | Search for a word inside a file, with the highlighted snippet |
| `22-app-history.png` | History tab with versions (Download / Restore) |
| `23-app-duplicate.png` | "Already on file" duplicate warning |
| `24-app-trash.png` | Trash drawer with days left |
| `25-app-activity.png` | Activity log grouped by day |
| `26-app-night.png` | Night mode |
| `27-code-repository.png` | `repositories.py` interface + `PostgresDocumentRepository` + factory |
| `28-code-service.png` | `services.py` constructor + `upload_document` |
| `29-code-observer.png` | `events.py` EventBus + `observers.py` |
| `30-code-inmemory.png` | `tests.py` in-memory repository + a service test |
| `31-search-objects.png` | VS Code search for `.objects.` showing it only in `repositories.py` / tests / migrations |

---

## 5. PDF documentation outline

Write it in Google Docs or Word and export to PDF. Suggested structure:

1. **Title page**: project title, course, members, instructor, date
2. **Introduction**: background, problem, objectives, scope and limitations
3. **System Overview**: purpose, users, features (from README), screenshots 19–26
4. **Technologies Used**: table from README
5. **System Architecture**: README architecture diagram and service table; explain browser → web → db, the worker and the job queue, the network and the shared volumes
6. **Software Design Pattern Implementation** (**required section title**): copy `docs/DESIGN_PATTERN.md` Part A §A1–A7 (Repository), then Part B (Observer) as a subsection; add screenshots 27–31
7. **Docker Implementation**
   - 7.1 Containerization vs virtualization (§8 below)
   - 7.2 Docker architecture (§8 below)
   - 7.3 Dockerfile: full file + line-by-line explanation, and `entrypoint.sh`
   - 7.4 Docker Compose: full `compose.yaml` and an explanation of the three services, the one-image/two-commands design, healthchecks and `depends_on`, and scaling the worker
   - 7.5 Port mapping, 7.6 Environment variables (`.env.example`, why `.env` is not committed, `RUN_MIGRATIONS`), 7.7 Volumes (why web and worker share `media_data`)
   - 7.8 Container lifecycle: commands with screenshots 01–14, and the worker stop/start/scale demo (16–18)
8. **Testing Results**: test table (feature, steps, expected, actual, pass/fail), automated test output (screenshot 15), persistence test, worker offline test
9. **Advantages and Limitations of Docker** (§8)
10. **Conclusion**
11. **References / Appendix**: GitHub link, YouTube link, member contributions, font licenses (SIL OFL)

Put the finished PDF in `docs/` and update the links at the top of `README.md`.

---

## 6. Push to GitHub

One member creates an **empty** repository on GitHub (no README, no .gitignore), then from the project folder runs:

```powershell
git init
git add .
git status                      # check that .env is NOT in the list
git commit -m "FILED. — Dockerized document management system"
git branch -M main
git remote add origin https://github.com/<username>/<repo>.git
git push -u origin main
```

Then add the other members as collaborators (Settings → Collaborators) so each person can push their own commits; contribution history counts. Make the repository **public**, or add the instructor as a collaborator.

**Clean-environment test** (Section IX #12): another member clones the repo into a new folder and follows **only the README**. Anything that goes wrong means the README needs fixing.

---

## 7. Final submission checklist

- [ ] App works end-to-end (Section 2 checklist)
- [ ] `docker compose exec web python manage.py test` passes (35 tests)
- [ ] `.env` is **not** in the GitHub repo; `.env.example` is
- [ ] README: member names, YouTube link and PDF link filled in
- [ ] Repository contains source code, `Dockerfile`, `compose.yaml`, README, docs, screenshots
- [ ] Fresh clone + README tested on a second laptop
- [ ] PDF includes the **"Software Design Pattern Implementation"** section with all 7 points, code snippets and diagram
- [ ] Screenshots of build, running containers, port mapping, volumes, worker, app, and design-pattern code
- [ ] Video covers all 17 points in Section 3, and every member speaks
- [ ] YouTube visibility is **Public or Unlisted**; link opened in a private/incognito window to confirm access
- [ ] Submitted: GitHub link, PDF, screenshots, YouTube link — **on or before Dec 20, 2026**

---

## 8. Concepts every member should be able to explain

The instructor may ask any member these questions (learning objectives 1, 2, 8 and 10).

**Containerization vs virtual machines**
- A **VM** virtualizes hardware. Each VM runs a full guest OS on a hypervisor, so it takes GBs of disk and minutes to boot.
- A **container** virtualizes the OS. Containers share the host kernel and isolate processes (namespaces, cgroups), so they take MBs and start in seconds.
- Our web and worker containers use `python:3.12-slim`, and the DB uses `postgres:16-alpine`. Neither contains a full operating system install.

**Docker architecture**
- **Client** (`docker` CLI) sends commands to the **daemon** (`dockerd`) through the Docker Engine API.
- The **daemon** builds images and runs containers. Docker Desktop runs it inside a WSL 2 Linux VM on Windows.
- **Image**: a read-only template made of layers (our `docman-web`, built from the Dockerfile).
- **Container**: a running instance of an image with a writable layer (`docman_web`, `docman-worker-1`, `docman_db`). **One image can run as several different containers**: web and worker are the same image with a different command.
- **Registry**: where images are stored and pulled from. We pull `python` and `postgres` from **Docker Hub**, and could push `docman-web` there.
- **Volumes** store data outside the container (`postgres_data`, `media_data`). **Networks** let containers reach each other by name (`backend`).

**Why there is a separate worker container**
Reading a 50-page PDF and rendering a thumbnail takes time. Doing it inside the web request would make uploads slow, and one big file could block the site. The web container only *queues* a job (a row in PostgreSQL), and the worker does the slow work in the background. Each container has one job. The worker can be stopped, restarted or scaled (`--scale worker=3`) without touching the website.

**How two workers avoid processing the same file**
They claim jobs with `SELECT … FOR UPDATE SKIP LOCKED`: a worker locks the job row it takes, and the others skip locked rows. If a worker is killed mid-job, the next worker that starts puts any job stuck in "running" for more than 5 minutes back in the queue. A normal `docker compose stop` sends SIGTERM, and the worker finishes its current job before exiting.

**Why only the web container runs migrations**
If web and every worker ran `migrate` at the same time, they could collide. `RUN_MIGRATIONS=1` is set for web and `0` for the worker, and the worker only starts after web is healthy (migrations are done).

**Why the Dockerfile copies `requirements.txt` before the code**
Docker caches each layer. Dependencies change rarely, so copying them first means a code change doesn't reinstall every package on each build.

**Why the database has no `ports:`**
Only the web and worker containers need it, and they reach `db:5432` over the internal network. Not publishing it is safer.

**Why `.env` is not committed**
It holds the secret key and DB password. The brief says not to expose secrets in the repository. `.env.example` documents which variables are needed.

**Docker in DevOps / CI/CD / microservices**
- *DevOps*: the same image runs on a developer laptop, a test server and production, which removes environment differences.
- *CI/CD*: a pipeline (e.g. GitHub Actions) can run `docker build`, run the tests inside the container, and push the image to a registry automatically on every commit.
- *Microservices*: each service is its own container that can be scaled, updated and replaced independently. Our worker shows this: it scales from 1 to 3 copies with one command while the website keeps running.

**Advantages of Docker for this project**
- Consistent environment for all members: nobody installs Python, PostgreSQL, or the PDF libraries.
- One command (`docker compose up`) starts the whole three-service system in the right order.
- Isolation: the app's dependencies can't conflict with other software on the laptop.
- Data persists in volumes, independent of the container lifecycle.
- Background work scales horizontally (`--scale worker=N`).
- Easy to reset (`down -v`), rebuild and share.

**Limitations of Docker for this project**
- Docker Desktop needs virtualization/WSL 2 and uses a lot of RAM on Windows.
- Learning curve (images vs containers, volumes, networking, line-ending issues on Windows).
- Volumes live inside Docker's storage, so backups need extra steps (`pg_dump`, copying volumes).
- Containers share the host kernel, which gives weaker isolation than a VM.
- Compose runs on a single host; scaling across servers needs an orchestrator such as Kubernetes or Docker Swarm.
