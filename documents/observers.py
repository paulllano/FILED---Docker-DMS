"""
Observers: each one reacts to events published on the EventBus (see events.py).
They depend on repositories, never on the ORM directly.
"""
from . import events
from .models import Activity
from .repositories import ActivityRepository, DjangoActivityRepository, DjangoJobRepository, JobRepository


class ActivityLogger:
    """Writes every event to the audit trail shown in the Activity tab."""

    def __init__(self, activity: ActivityRepository):
        self.activity = activity

    def __call__(self, event: events.Event) -> None:
        self.activity.add(Activity(
            document_id=event.document_id if event.name != events.DOCUMENT_PURGED else None,
            document_ref=event.document_ref,
            document_title=event.document_title[:200],
            event=event.name,
            summary=event.summary[:255],
            actor=event.actor[:100],
        ))


class ProcessingScheduler:
    """Queues a job for the worker container whenever a record gets a new file."""

    TRIGGERS = (events.DOCUMENT_FILED, events.FILE_REPLACED, events.VERSION_RESTORED)

    def __init__(self, jobs: JobRepository):
        self.jobs = jobs

    def __call__(self, event: events.Event) -> None:
        if event.document_id is not None:
            self.jobs.enqueue(event.document_id)


def register_default_observers(bus: events.EventBus) -> None:
    bus.subscribe(events.ALL_EVENTS, ActivityLogger(DjangoActivityRepository()))
    scheduler = ProcessingScheduler(DjangoJobRepository())
    for name in ProcessingScheduler.TRIGGERS:
        bus.subscribe(name, scheduler)
