import logging

from celery import shared_task
from django.db import OperationalError
from django.utils import timezone
from telemetry.dispatch import dispatch_event
from telemetry.models import EventStatus, LearningEvent

from .services import AdaptationEngine, recoverable_heads, session_backlog

logger = logging.getLogger(__name__)


@shared_task(
    ignore_result=True,
    acks_late=True,
    reject_on_worker_lost=True,
    autoretry_for=(OperationalError,),
    retry_backoff=True,
    retry_kwargs={"max_retries": 3},
)
def process_learning_event(event_id):
    session_id = (
        LearningEvent.objects.filter(pk=event_id).values_list("session_id", flat=True).first()
    )
    if session_id is None:
        return
    # A message wakes the session. PostgreSQL determines which event goes first.
    for _ in range(25):
        head = session_backlog().filter(session_id=session_id).first()
        if head is None or head.status == EventStatus.FAILED:
            return
        if AdaptationEngine.process(head.pk) is None:
            return


@shared_task(ignore_result=True)
def recover_pending_events():
    now = timezone.now()
    for event_id, received_at in list(
        recoverable_heads(now).values_list("pk", "received_at")[:100]
    ):
        logger.info(
            "learning_event_recovery_dispatch event_id=%s pending_age_s=%.1f",
            event_id,
            (now - received_at).total_seconds(),
        )
        dispatch_event(event_id)
