"""
The worker container's main loop:  python manage.py run_worker

  * takes queued jobs from the database (SELECT ... FOR UPDATE SKIP LOCKED,
    so `docker compose up --scale worker=3` is safe: no job runs twice);
  * extracts text and makes thumbnails (documents/processing.py);
  * writes a heartbeat every few seconds so the web app can show it is alive;
  * once a minute, removes records that have been in the trash for 30 days;
  * stops cleanly on SIGTERM (`docker compose stop worker`), finishing the
    current job first.
"""
import signal
import socket
import time
from datetime import timedelta

from django.core.management.base import BaseCommand
from django.db import DatabaseError, close_old_connections
from django.utils import timezone

from documents.processing import DocumentProcessor
from documents.repositories import DjangoJobRepository, DjangoWorkerRepository
from documents.services import DocumentService


class Command(BaseCommand):
    help = "Process queued documents (text extraction, thumbnails) until stopped."

    def add_arguments(self, parser):
        parser.add_argument("--poll", type=float, default=2.0, help="Seconds to wait when the queue is empty.")
        parser.add_argument("--once", action="store_true", help="Process everything queued, then exit.")

    def handle(self, *args, poll: float, once: bool, **options):
        self.running = True
        signal.signal(signal.SIGTERM, self._stop)
        signal.signal(signal.SIGINT, self._stop)

        name = socket.gethostname()
        started = timezone.now()
        processor = DocumentProcessor(name=name)
        workers, jobs = DjangoWorkerRepository(), DjangoJobRepository()
        done, last_beat, last_housekeeping = 0, 0.0, 0.0

        self._say(f"worker {name} started, polling every {poll}s")
        requeued = jobs.requeue_stale(timezone.now() - timedelta(minutes=5))
        if requeued:
            self._say(f"put {requeued} interrupted job(s) back in the queue")

        while self.running:
            try:
                if time.monotonic() - last_beat > 3:
                    workers.beat(name, started, done)
                    last_beat = time.monotonic()
                if time.monotonic() - last_housekeeping > 60:
                    purged = DocumentService().purge_expired(actor=name)
                    if purged:
                        self._say(f"removed {purged} record(s) older than 30 days from the trash")
                    last_housekeeping = time.monotonic()

                job = processor.run_once()
                if job is not None:
                    done += 1
                    workers.beat(name, started, done)
                    continue  # look for the next job straight away
                if once:
                    break
                time.sleep(poll)
            except DatabaseError as exc:  # e.g. `docker compose stop db` during the demo
                self._say(f"database unavailable ({exc.__class__.__name__}), retrying in 5s")
                close_old_connections()
                time.sleep(5)

        try:
            workers.remove(name)
        except DatabaseError:
            pass
        self._say(f"worker {name} stopped after {done} job(s)")

    def _stop(self, signum, frame):
        self._say("stop signal received, finishing the current job")
        self.running = False

    def _say(self, text: str) -> None:
        self.stdout.write(f"[worker] {text}")
        self.stdout.flush()
