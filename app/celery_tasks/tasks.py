from accounts.models import JWTSession
from celery import shared_task
from django.utils import timezone


@shared_task(ignore_result=True)
def remove_expired_jwt_sessions():
    JWTSession.objects.filter(expires_at__lte=timezone.now()).delete()
