# Software Design Pattern Implementation

> This section follows the seven points required by the project brief (Section IV-B). It can be copied directly into the PDF documentation.
>
> **FILED.** uses **two** patterns that work together:
> - **Part A, Repository pattern (main pattern):** how the system stores and reads data.
> - **Part B, Observer pattern (supporting pattern):** how the system reacts when data changes.
>
> If the PDF must present a single pattern, use Part A and treat Part B as an extension.

---

# Part A — Repository Pattern

## A1. Selected Design Pattern

**Repository Pattern**, combined with a **Service Layer** that receives repositories through **dependency injection**.

## A2. Purpose

The Repository Pattern separates **data-access operations** from **business logic**. A repository acts like a collection of domain objects (`get_by_id`, `search`, `add`, `trash`, `restore`…). It hides *how* and *where* the data is stored: SQL queries, the Django ORM, PostgreSQL full-text search, the PostgreSQL container, and the files on the `media_data` volume.

Code that needs data asks a repository for it and never builds queries itself. As a result:

- every database query in the system lives in **one file** (`documents/repositories.py`);
- business rules (allowed file types, size limits, duplicate detection, "only trashed records can be purged", the 30-day trash limit) live in **another file** (`documents/services.py`) and contain no database code;
- views only translate HTTP requests into service calls.

## A3. Reason for Selection

A Document Management System is mostly **data-access work**: storing records and files, keeping old versions, searching, filtering, trashing and restoring. The Repository Pattern fits it for these reasons:

| System characteristic | Why the Repository Pattern helps |
|---|---|
| Every record has **several stores**: a row in PostgreSQL, the current file, old version files and a thumbnail on a Docker volume | The repository keeps them in step in one place. `replace_file()` archives the old file as a version before saving the new one, and `purge()` removes the row *and* every file. No view or service can forget one part. |
| Search must look **inside** documents and rank the results | PostgreSQL full-text search is a second implementation of the same `search()` method. The rest of the system doesn't know it exists. |
| The app runs on **PostgreSQL in Docker**, and also on **SQLite** when the image runs alone | A factory picks the right repository and the business logic doesn't care which. |
| Upload, version and trash rules must be **tested reliably** | Services are tested with in-memory repositories, with no database container. |
| The brief lists it for "managing database operations in inventory or student information systems" | A document archive is the same kind of record-management system. |

Patterns we considered:
- **MVC/MVT**: Django already provides it, so it would show little of our own design work.
- **Singleton / Factory**: useful as helpers (we use a small factory, `document_repository()`), but they don't address the main problem, which is managing stored records and files.

## A4. Implementation

| Layer | File | Responsibility | Talks to |
|---|---|---|---|
| **Presentation** (views) | `documents/views.py` | Read the request, call a service, render a template, redirect or return JSON | Services only |
| **Business logic** (services) | `documents/services.py` | Validate files, detect duplicates, decide versions, trash rules, publish events | Repository **interfaces** only (and the event bus, Part B) |
| **Data access** (repositories) | `documents/repositories.py` | Five interfaces plus Django/PostgreSQL implementations; database and file storage | Django ORM → PostgreSQL, storage → `media_data` volume |
| **Alternative data access** | `documents/tests.py` | In-memory implementations of all five interfaces | Python dictionaries and lists |

The five repository interfaces:

| Interface | Stores | Production implementation |
|---|---|---|
| `DocumentRepository` | records, files, versions, thumbnails, trash | `DjangoDocumentRepository`, `PostgresDocumentRepository` |
| `CategoryRepository` | folders | `DjangoCategoryRepository` |
| `ActivityRepository` | the activity log | `DjangoActivityRepository` |
| `JobRepository` | the worker's job queue | `DjangoJobRepository` |
| `WorkerRepository` | worker heartbeats (which workers are alive) | `DjangoWorkerRepository` |

A request flows like this (example: uploading a file):

1. The `document_upload` view validates the form and calls `DocumentService().upload_document(...)`.
2. `DocumentService` checks the extension and size, computes the file's SHA-256 and asks **`documents.find_by_checksum()`** whether it is already on file (if so, it raises `DuplicateError`). It then looks up the folder **through `CategoryRepository`**, builds a `Document` and calls **`documents.add()`**.
3. `DjangoDocumentRepository.add()` saves the row to PostgreSQL (`docman_db`) and the file to `/app/media` (volume `media_data`).
4. The service publishes a `document.filed` event (Part B), and the view redirects or returns JSON.

You can confirm the separation with a search: **no view and no service contains `.objects.`**. Every ORM query is in `repositories.py`.

## A5. Code Implementation

### A5.1 The repository interface (abstraction)

`documents/repositories.py` defines **what** operations exist, not how they work (abridged):

```python
class DocumentRepository(ABC):
    """Contract for any component that can store and retrieve documents."""

    @abstractmethod
    def get_by_id(self, document_id: int, include_trashed: bool = False) -> Document | None: ...
    @abstractmethod
    def search(self, query: str = "", category_id: int | None = None, sort: str = "newest") -> list[Document]: ...
    @abstractmethod
    def find_by_checksum(self, checksum: str, exclude_id: int | None = None) -> Document | None: ...
    @abstractmethod
    def versions(self, document: Document) -> list[DocumentVersion]: ...
    @abstractmethod
    def add(self, document: Document) -> Document: ...
    @abstractmethod
    def replace_file(self, document: Document, new_file: File) -> Document:
        """Keep the current file as a version, then store the new one."""
    @abstractmethod
    def restore_version(self, document: Document, version: DocumentVersion) -> Document: ...
    @abstractmethod
    def trash(self, document: Document) -> Document: ...
    @abstractmethod
    def restore(self, document: Document) -> Document: ...
    @abstractmethod
    def purge(self, document: Document) -> None:
        """Delete the record, its file, its thumbnail and every old version file."""
    # ... plus stats(), trash_stats(), recent(), trashed(), trashed_before(), save(), attach_thumbnail()
```

`ABC` and `@abstractmethod` make Python refuse to create a repository class that doesn't implement every operation.

### A5.2 The concrete repository (Django ORM + PostgreSQL + file storage)

```python
class DjangoDocumentRepository(DocumentRepository):
    @transaction.atomic
    def replace_file(self, document, new_file):
        current = Document.objects.get(pk=document.pk)    # the file as stored
        ...
        self._archive_current_file(snapshot)              # old file becomes "version N"
        self._drop_thumbnail(document)
        document.file = new_file
        document.version = current.version + 1
        document.save()
        return document

    def trash(self, document):
        document.deleted_at = timezone.now()              # soft delete: nothing is removed yet
        document.save(update_fields=["deleted_at"])
        return document

    def purge(self, document):
        storage = document.file.storage
        names = [document.file.name, document.thumbnail.name if document.thumbnail else ""]
        names += [v.file.name for v in document.versions.all()]
        document.delete()                                 # versions and jobs go with it (CASCADE)
        for name in filter(None, names):
            storage.delete(name)                          # remove every file from the volume
```

### A5.3 Two implementations of one search, and a factory that picks one

```python
class PostgresDocumentRepository(DjangoDocumentRepository):
    """Same interface, smarter search: PostgreSQL full-text search over the title,
    description, file name and the text the worker extracted from inside the file."""

    def search(self, query="", category_id=None, sort="newest"):
        if not query:
            return super().search(query, category_id, sort)
        vector = (SearchVector("title", weight="A", config="english")
                  + SearchVector("original_filename", weight="A", config="english")
                  + SearchVector("description", weight="B", config="english")
                  + SearchVector("extracted_text", weight="C", config="english"))
        ts_query = SearchQuery(query, search_type="websearch", config="english")
        qs = (self._active()
              .annotate(search=vector, rank=SearchRank(vector, ts_query))
              .filter(Q(search=ts_query) | self._text_filter(query))
              .annotate(headline=SearchHeadline("extracted_text", ts_query, ...)))
        ...   # order by rank, turn the headline into a safe highlighted snippet


def document_repository() -> DocumentRepository:
    """Factory: full-text search on PostgreSQL, plain matching elsewhere (SQLite fallback)."""
    if connection.vendor == "postgresql":
        return PostgresDocumentRepository()
    return DjangoDocumentRepository()
```

### A5.4 The service depends on the interfaces, not the database

`documents/services.py`:

```python
class DocumentService:
    def __init__(self, documents=None, categories=None, bus=None, activity=None):
        # Dependency injection: production uses the Django repositories and the
        # real event bus; tests pass in-memory repositories and their own bus.
        self.documents = documents or document_repository()
        self.categories = categories or DjangoCategoryRepository()
        self.bus = bus or get_event_bus()
        self.activity = activity or DjangoActivityRepository()

    def upload_document(self, *, title, uploaded_file, description="", category_id=None, allow_duplicate=False):
        self._validate_file(uploaded_file)                        # rule: type and size
        checksum = file_checksum(uploaded_file)
        existing = self.documents.find_by_checksum(checksum)      # via DocumentRepository
        if existing and not allow_duplicate:
            raise DuplicateError(existing)                        # rule: no accidental duplicates
        document = Document(title=title.strip(), description=description.strip(),
                            category=self._resolve_category(category_id),   # via CategoryRepository
                            file=uploaded_file, checksum=checksum, status=Document.Status.QUEUED)
        self._apply_file_metadata(document, uploaded_file)
        self.documents.add(document)                              # via DocumentRepository
        self._publish(events.DOCUMENT_FILED, document, f"Filed {document.original_filename}")
        return document

    def purge_document(self, document_id, actor="web", reason="Removed for good"):
        document = self.get_document(document_id, include_trashed=True)
        if not document.is_trashed:                               # rule: trash first
            raise ValidationError(f"{document.ref} is not in the trash. Move it to the trash first.")
        self._publish(events.DOCUMENT_PURGED, document, reason, actor=actor)
        self.documents.purge(document)
        return document
```

The service holds the **rules** and no SQL or ORM queries. It only knows that `self.documents` has methods like `find_by_checksum()` and `add()`.

### A5.5 The view only calls the service

```python
def document_delete(request, pk: int):
    service = DocumentService()
    document = _get_document_or_404(service, pk)
    if request.method == "POST":
        service.delete_document(pk)
        messages.success(request, f"Moved {document.ref} “{document.title}” to the trash.",
                         extra_tags=f"restore:{pk}")          # the toast shows an Undo button
        return redirect(_safe_next(request, reverse("records")))
    ...
```

### A5.6 Proof of decoupling: swapping the repository

`documents/tests.py` contains in-memory implementations of every interface. The same `DocumentService` runs against them:

```python
class InMemoryDocumentRepository(DocumentRepository):
    def __init__(self):
        self._items: dict[int, Document] = {}
    def find_by_checksum(self, checksum, exclude_id=None):
        return next((d for d in self._items.values() if d.checksum == checksum and d.pk != exclude_id), None)
    ...

class DocumentServiceTests(SimpleTestCase):          # SimpleTestCase = database access is forbidden
    def setUp(self):
        self.service = DocumentService(documents=InMemoryDocumentRepository(),
                                       categories=InMemoryCategoryRepository(["Reports", "Memos"]),
                                       bus=self.bus, activity=self.activity)

    def test_duplicate_file_is_detected_and_can_be_overridden(self):
        first = self.service.upload_document(title="Original", uploaded_file=make_file("a.pdf"))
        with self.assertRaises(DuplicateError) as caught:
            self.service.upload_document(title="Same bytes", uploaded_file=make_file("b.pdf"))
        self.assertEqual(caught.exception.existing.pk, first.pk)
```

Django's `SimpleTestCase` raises an error if any database query is attempted, so these passing tests show the business logic doesn't depend on the database.

## A6. Architecture Diagram

```mermaid
classDiagram
    direction LR

    class Views {
        <<views.py>>
        records()
        document_upload()
        document_edit()
        document_delete()
        version_restore()
        trash_list()
    }

    class DocumentService {
        <<services.py>>
        -documents: DocumentRepository
        -categories: CategoryRepository
        -activity: ActivityRepository
        -bus: EventBus
        +upload_document()
        +update_document()
        +restore_version()
        +delete_document()
        +restore_document()
        +purge_document()
    }

    class DocumentRepository {
        <<interface>>
        +search()
        +find_by_checksum()
        +add()
        +replace_file()
        +restore_version()
        +trash()
        +restore()
        +purge()
    }
    class CategoryRepository { <<interface>> }
    class ActivityRepository { <<interface>> }
    class JobRepository { <<interface>> }

    class DjangoDocumentRepository
    class PostgresDocumentRepository {
        +search() full-text, ranked
    }
    class InMemoryDocumentRepository { <<tests.py>> }

    class PostgreSQL { <<docman_db container>> }
    class MediaVolume { <<media_data volume>> }

    Views --> DocumentService : calls
    DocumentService --> DocumentRepository : depends on
    DocumentService --> CategoryRepository : depends on
    DocumentService --> ActivityRepository : depends on
    DocumentRepository <|.. DjangoDocumentRepository : implements
    DjangoDocumentRepository <|-- PostgresDocumentRepository : extends
    DocumentRepository <|.. InMemoryDocumentRepository : implements
    DjangoDocumentRepository --> PostgreSQL : rows
    DjangoDocumentRepository --> MediaVolume : files
```

Plain-text version (for the PDF if Mermaid is not available):

```
          ┌──────────────────────────────────────────────┐
          │  PRESENTATION — views.py + templates          │
          └───────────────────────┬──────────────────────┘
                                  │ calls
          ┌───────────────────────▼──────────────────────┐
          │  BUSINESS LOGIC — services.py                 │
          │  DocumentService, CategoryService, Queue…     │
          └───────────────────────┬──────────────────────┘
                                  │ depends on (interfaces)
          ┌───────────────────────▼──────────────────────┐
          │  «interface» Document / Category / Activity / │
          │              Job / Worker Repository          │
          └──────────┬─────────────────────────┬─────────┘
           implements│                         │implements
 ┌───────────────────▼──────────┐   ┌──────────▼─────────────────┐
 │ Django…Repository             │   │ InMemory…Repository         │
 │ PostgresDocumentRepository    │   │ (unit tests)                │
 └──────┬───────────────┬───────┘   └────────────────────────────┘
        │               │
 ┌──────▼──────┐ ┌──────▼─────────────┐
 │ PostgreSQL  │ │ media_data volume  │
 │ (docman_db) │ │ files, versions,   │
 └─────────────┘ │ thumbnails         │
                 └────────────────────┘
```

> To export a Mermaid diagram as an image for the PDF, paste it into https://mermaid.live and download a PNG or SVG.

## A7. Benefits and Limitations

### Benefits

| Benefit | How it shows in FILED. |
|---|---|
| **Separation of concerns** | Queries are in `repositories.py`, rules in `services.py`, HTTP handling in `views.py`. Each file has one job, which makes the code easier to read and to divide among group members. |
| **Maintainability: proven in practice** | We added PostgreSQL full-text search *after* the app was working. It became **one new class** (`PostgresDocumentRepository`) and a three-line factory. No service, view or template changed. Trash and versions were likewise new repository methods behind the same services. |
| **Data integrity** | Replacing a file always keeps the old one as a version, and purging always removes every file, because each is one repository method that every caller uses. |
| **Testability** | Business rules (duplicates, versions, trash, expiry) are tested in milliseconds with in-memory repositories, without the PostgreSQL container. |
| **Flexibility** | PostgreSQL ↔ SQLite already works. Cloud storage such as S3 would be one new repository class. |
| **Reusability** | The same services back the web pages, the worker container's housekeeping (`purge_expired`) and the `seed_categories` command, and could back a future REST API. |

### Limitations

| Limitation | Notes |
|---|---|
| **More code and indirection** | A read passes through view → service → repository instead of one ORM call, and there are more files to navigate. |
| **Overlap with the Django ORM** | The ORM is already an abstraction over SQL, so the repository adds a second layer. Some Django conveniences (`ModelForm.save()`, generic views) can't be used without bypassing the pattern. |
| **Interfaces must be kept in sync** | Every new query must be added to the interface *and* every implementation, including the in-memory one used by the tests. |
| **Leaky abstraction** | Repositories return Django model instances, so services still know about Django models. Full isolation would need separate plain domain objects, which we judged too complex for this project. |
| **Hidden performance costs** | Hiding queries behind methods can hide inefficient access (N+1 queries). We use `select_related("category")` and annotated counts inside the repositories to avoid this. |

---

# Part B — Observer Pattern

## B1. Selected Design Pattern

**Observer Pattern** (publish/subscribe), implemented as an in-process **event bus**.

## B2. Purpose

The Observer Pattern lets one object (the **subject**) notify many others (the **observers**) when something happens, *without knowing who they are*. In **FILED.**, `DocumentService` publishes an event after each change ("document filed", "file replaced", "moved to the trash"…), and independent observers react:

- **`ActivityLogger`** writes every event to the activity log, shown in the record's *Activity* tab and on the `/activity/` page.
- **`ProcessingScheduler`** queues a job for the **worker container** whenever a record gets a new file.

## B3. Reason for Selection

| Need | Why the Observer Pattern helps |
|---|---|
| Every change must appear in the **activity log** | Without the pattern, every service method would need its own "write a log line" call, and a forgotten call would mean a missing log entry. With it, one observer subscribed to *all* events covers every change, including future ones. |
| New files must reach the **worker container** | The service shouldn't know a worker or a job queue exists. It reports what happened, and the scheduler decides that a new file needs processing. |
| The project should be easy to **extend** | Email notifications, webhooks or cache refreshes are each one more observer. The service code stays untouched. |
| It fits the Repository design | Observers receive their repositories through their constructors, just like services, so they are testable in memory too. |

## B4. Implementation

| Part | File | Role |
|---|---|---|
| `Event` | `documents/events.py` | Immutable message: event name, record number and title, summary, actor |
| `EventBus` | `documents/events.py` | The **subject**: keeps a list of observers per event name and notifies them |
| `ActivityLogger` | `documents/observers.py` | Observer subscribed to `*` (all events) → `ActivityRepository.add()` |
| `ProcessingScheduler` | `documents/observers.py` | Observer subscribed to `filed`, `file_replaced`, `version_restored` → `JobRepository.enqueue()` |
| `DocumentService._publish()` | `documents/services.py` | The publisher, called after each successful change |
| `run_worker` | `documents/management/commands/run_worker.py` | The worker container: claims queued jobs and publishes `processing.done` / `processing.failed` |

The events published:

| Event | Published when | Activity log | Queues a worker job |
|---|---|---|---|
| `document.filed` | A file is uploaded | ✓ | ✓ |
| `document.updated` | Title, description or folder changed | ✓ | |
| `document.file_replaced` | A new file replaces the current one | ✓ | ✓ |
| `document.version_restored` | An older version is made current | ✓ | ✓ |
| `document.trashed` / `document.restored` | Moved to / back from the trash | ✓ | |
| `document.purged` | Removed for good (by a user, or by the worker after 30 days) | ✓ | |
| `processing.done` / `processing.failed` | The worker finished reading a file | ✓ | |

## B5. Code Implementation

### B5.1 The subject: `EventBus`

```python
@dataclass(frozen=True)
class Event:
    name: str
    document_id: int | None
    document_ref: str
    document_title: str
    summary: str
    actor: str = "web"
    data: dict = field(default_factory=dict)


class EventBus:
    """The subject: keeps a list of observers per event name and notifies them."""

    def __init__(self):
        self._subscribers: dict[str, list[Handler]] = defaultdict(list)

    def subscribe(self, event_name: str, handler: Handler) -> None:
        self._subscribers[event_name].append(handler)

    def publish(self, event: Event) -> None:
        for handler in self._subscribers[event.name] + self._subscribers[ALL_EVENTS]:
            handler(event)
```

### B5.2 The observers

```python
class ActivityLogger:
    """Writes every event to the audit trail shown in the Activity tab."""
    def __init__(self, activity: ActivityRepository):
        self.activity = activity

    def __call__(self, event):
        self.activity.add(Activity(document_id=..., document_ref=event.document_ref,
                                   document_title=event.document_title, event=event.name,
                                   summary=event.summary, actor=event.actor))


class ProcessingScheduler:
    """Queues a job for the worker container whenever a record gets a new file."""
    TRIGGERS = (events.DOCUMENT_FILED, events.FILE_REPLACED, events.VERSION_RESTORED)

    def __init__(self, jobs: JobRepository):
        self.jobs = jobs

    def __call__(self, event):
        if event.document_id is not None:
            self.jobs.enqueue(event.document_id)


def register_default_observers(bus):
    bus.subscribe(events.ALL_EVENTS, ActivityLogger(DjangoActivityRepository()))
    scheduler = ProcessingScheduler(DjangoJobRepository())
    for name in ProcessingScheduler.TRIGGERS:
        bus.subscribe(name, scheduler)
```

### B5.3 The publisher only announces what happened

```python
def delete_document(self, document_id):
    document = self.get_document(document_id)
    self.documents.trash(document)
    self._publish(events.DOCUMENT_TRASHED, document, "Moved to the trash")
    return document
```

`delete_document` doesn't write the log itself and doesn't know anything is listening.

### B5.4 Across containers: the worker closes the loop

`ProcessingScheduler` (in the **web** container) writes a `Job` row to PostgreSQL. The **worker** container claims it safely, even with several workers running:

```python
def claim_next(self, worker):                      # DjangoJobRepository
    with transaction.atomic():
        job = (Job.objects.select_for_update(skip_locked=True)   # two workers never take the same job
               .filter(state=Job.State.QUEUED).order_by("created_at", "id").first())
        ...
```

The worker extracts the text and makes a thumbnail, then publishes `processing.done` on its own bus. `ActivityLogger` records it with the worker's container name as the actor, so the activity log shows lines like *"Read by the worker: 7 pages, 1,204 words, thumbnail made (0.4s)"* with the worker's container ID beside it.

### B5.5 Proof: a new observer needs no service change

```python
def test_a_new_observer_needs_no_service_change(self):
    seen = []
    self.bus.subscribe(events.DOCUMENT_TRASHED, lambda event: seen.append(event.document_ref))
    doc = self.service.upload_document(title="Plan", uploaded_file=make_file())
    self.service.delete_document(doc.pk)
    self.assertEqual(seen, [doc.ref])
```

## B6. Architecture Diagram

```mermaid
sequenceDiagram
    participant B as Browser
    participant V as View (web)
    participant S as DocumentService
    participant E as EventBus
    participant L as ActivityLogger
    participant P as ProcessingScheduler
    participant DB as PostgreSQL
    participant W as Worker container

    B->>V: POST /documents/upload/
    V->>S: upload_document()
    S->>DB: DocumentRepository.add()
    S->>E: publish(document.filed)
    E->>L: notify
    L->>DB: ActivityRepository.add()
    E->>P: notify
    P->>DB: JobRepository.enqueue()
    V-->>B: 201 / redirect
    W->>DB: claim_next() FOR UPDATE SKIP LOCKED
    W->>W: extract text, make thumbnail
    W->>DB: save_processing(), complete()
    W->>E: publish(processing.done) → ActivityLogger
```

Plain-text version:

```
 DocumentService ──publish(Event)──► EventBus ──┬──► ActivityLogger ──────► Activity table
   (web container)                              │      (subscribed to *)
                                                └──► ProcessingScheduler ─► Job table ──┐
                                                       (filed, replaced,                │ polled
                                                        version restored)               ▼
                                                                         worker container(s)
                                                                         extract text, thumbnail
                                                                         publish(processing.done)
```

## B7. Benefits and Limitations

### Benefits

| Benefit | How it shows in FILED. |
|---|---|
| **Loose coupling** | `DocumentService` has no import of the activity log or the job queue. It only knows the bus. |
| **Open for extension** | A new reaction is a new observer (see test B5.5). Adding the worker container needed no change to the upload code beyond publishing an event. |
| **Complete audit trail** | `ActivityLogger` subscribes to `*`, so every new event type is logged automatically. |
| **Testability** | Tests use a `RecordingBus` to check exactly which events a service published, and in-memory repositories to check the observers' effects. |

### Limitations

| Limitation | Notes |
|---|---|
| **Harder to follow the flow** | Reading `upload_document` doesn't show that a job gets queued; you have to know which observers are subscribed (see `register_default_observers`). |
| **Synchronous and in-process** | Observers run inside the same request. A slow observer slows the request, which is why heavy work (text extraction) is only *queued* by an observer and done in the worker container. |
| **Order and failure handling** | Observers run in subscription order, and an exception in one stops the rest. The two observers here are small database writes, so we accepted this. A larger system would use a message broker (RabbitMQ, Redis) with retries. |
| **Events are not durable** | If the web container crashed between saving a record and publishing its event, the event would be lost. The job queue *is* durable once written, and a starting worker re-queues jobs left stuck in "running" by a worker that was killed. |
