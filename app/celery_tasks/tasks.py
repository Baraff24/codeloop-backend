from celery import shared_task
from django.core.management import call_command


@shared_task(ignore_result=True)
def flush_expired_tokens():
    call_command("flushexpiredtokens")
