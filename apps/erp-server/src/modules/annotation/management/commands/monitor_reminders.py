"""Observe reminders independently of the workers and scheduler being observed."""

import logging
import signal
from threading import Event

from django.core.management.base import BaseCommand, CommandError
from django.db import close_old_connections

from modules.annotation import services

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = "Reconcile persisted reminders independently of Celery worker and Beat."
    # Infrastructure and project configuration faults are observations, not preflight gates.
    requires_system_checks = []

    def add_arguments(self, parser):
        parser.add_argument("--once", action="store_true")
        parser.add_argument("--interval", type=int, default=60)

    def handle(self, *args, **options):
        interval = options["interval"]
        if not 10 <= interval <= 3600:
            raise CommandError("interval must be between 10 and 3600 seconds")
        stopped = Event()
        previous_handlers = {}

        def stop(signum, frame):
            stopped.set()

        try:
            if not options["once"]:
                for signum in (signal.SIGINT, signal.SIGTERM):
                    previous_handlers[signum] = signal.getsignal(signum)
                    signal.signal(signum, stop)
            while not stopped.is_set():
                try:
                    close_old_connections()
                    # The public service owns overlap protection and all domain writes.
                    services.reconcile_reminders()
                except Exception:
                    # Exception text can contain connection URLs, credentials or response bodies.
                    logger.error("reminder_monitor_reconcile_failed")
                    if options["once"]:
                        raise CommandError("reminder_monitor_reconcile_failed") from None
                finally:
                    close_old_connections()
                if options["once"] or stopped.wait(interval):
                    break
        finally:
            for signum, handler in previous_handlers.items():
                signal.signal(signum, handler)
