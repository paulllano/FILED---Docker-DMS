r"""
OBSERVER PATTERN
================

The service layer *publishes* events ("a document was filed", "a file was
replaced", ...) without knowing who is interested. *Observers* subscribe to
the events they care about:

    DocumentService --publish(Event)--> EventBus --notify--> ActivityLogger      (writes the audit trail)
                                                  \-------> ProcessingScheduler (queues work for the worker)

Adding a new reaction (an email, a webhook, a cache refresh) means writing one
more observer and subscribing it. The service code does not change.
"""
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Callable

# Event names: the vocabulary the services publish.
DOCUMENT_FILED = "document.filed"
DOCUMENT_UPDATED = "document.updated"
FILE_REPLACED = "document.file_replaced"
VERSION_RESTORED = "document.version_restored"
DOCUMENT_TRASHED = "document.trashed"
DOCUMENT_RESTORED = "document.restored"
DOCUMENT_PURGED = "document.purged"
PROCESSING_DONE = "processing.done"
PROCESSING_FAILED = "processing.failed"
ALL_EVENTS = "*"


@dataclass(frozen=True)
class Event:
    name: str
    document_id: int | None
    document_ref: str
    document_title: str
    summary: str
    actor: str = "web"
    data: dict = field(default_factory=dict)

    @classmethod
    def for_document(cls, name: str, document, summary: str, actor: str = "web", **data) -> "Event":
        return cls(
            name=name,
            document_id=document.pk,
            document_ref=document.ref,
            document_title=document.title,
            summary=summary,
            actor=actor,
            data=data,
        )


Handler = Callable[[Event], None]


class EventBus:
    """The subject: keeps a list of observers per event name and notifies them."""

    def __init__(self):
        self._subscribers: dict[str, list[Handler]] = defaultdict(list)

    def subscribe(self, event_name: str, handler: Handler) -> None:
        self._subscribers[event_name].append(handler)

    def publish(self, event: Event) -> None:
        for handler in self._subscribers[event.name] + self._subscribers[ALL_EVENTS]:
            handler(event)


class NullEventBus(EventBus):
    """Publishes to nobody. Handy in tests that don't care about side effects."""

    def publish(self, event: Event) -> None:
        pass


_default_bus: EventBus | None = None


def get_event_bus() -> EventBus:
    """The application's bus, built once with the production observers attached."""
    global _default_bus
    if _default_bus is None:
        from .observers import register_default_observers  # avoid an import cycle

        bus = EventBus()
        register_default_observers(bus)
        _default_bus = bus
    return _default_bus
