import logging

from django.db import transaction

logger = logging.getLogger(__name__)


def dispatch_event(event_id):
    from adaptation.tasks import process_learning_event
    from config import celery_app

    # Keep publication short. Beat recovers the committed event if Redis is unavailable.
    try:
        with celery_app.producer_pool.acquire(block=True, timeout=0.15) as producer:
            process_learning_event.apply_async(args=[str(event_id)], producer=producer, retry=False)
    except Exception as error:
        logger.warning(
            "learning_event_dispatch_deferred event_id=%s error=%s", event_id, type(error).__name__
        )


def dispatch_after_commit(event_id):
    transaction.on_commit(lambda: dispatch_event(event_id))
