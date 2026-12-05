import uuid

from django.db import models

from .dispatch import dispatch_after_commit


class EventKind(models.TextChoices):
    ATTEMPT_CORRECT = "ATTEMPT_CORRECT", "Correct attempt"
    ATTEMPT_INCORRECT = "ATTEMPT_INCORRECT", "Incorrect attempt"
    HINT_REQUESTED = "HINT_REQUESTED", "Hint requested"


class EventSource(models.TextChoices):
    SERVER = "SERVER", "Server"
    CLIENT = "CLIENT", "Client"


class EventStatus(models.TextChoices):
    PENDING = "PENDING", "Pending"
    PROCESSED = "PROCESSED", "Processed"
    FAILED = "FAILED", "Failed"


class LearningEvent(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    session = models.ForeignKey("learning.LearningSession", on_delete=models.CASCADE)
    exercise = models.ForeignKey("learning.Exercise", on_delete=models.PROTECT)
    attempt = models.OneToOneField(
        "learning.Attempt", on_delete=models.CASCADE, null=True, blank=True, related_name="event"
    )
    event_key = models.UUIDField()
    kind = models.CharField(max_length=20, choices=EventKind)
    source = models.CharField(max_length=6, choices=EventSource)
    payload = models.JSONField(default=dict, blank=True)
    sequence_number = models.PositiveIntegerField()
    received_at = models.DateTimeField(auto_now_add=True)
    status = models.CharField(max_length=9, choices=EventStatus, default=EventStatus.PENDING)
    processed_at = models.DateTimeField(null=True, blank=True)
    processing_failures = models.PositiveSmallIntegerField(default=0)
    retry_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["sequence_number"]
        indexes = [
            models.Index(fields=["status", "received_at"]),
            models.Index(fields=["session", "exercise", "kind", "sequence_number"]),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["session", "sequence_number"], name="unique_session_event_sequence"
            ),
            models.UniqueConstraint(
                fields=["session", "source", "event_key"], name="unique_session_source_event_key"
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(
                        source=EventSource.SERVER,
                        kind__in=[EventKind.ATTEMPT_CORRECT, EventKind.ATTEMPT_INCORRECT],
                        attempt__isnull=False,
                    )
                    | models.Q(
                        source=EventSource.CLIENT,
                        kind=EventKind.HINT_REQUESTED,
                        attempt__isnull=True,
                    )
                ),
                name="event_source_matches_kind",
            ),
            models.CheckConstraint(
                condition=models.Q(status=EventStatus.PROCESSED, processed_at__isnull=False)
                | models.Q(
                    status__in=[EventStatus.PENDING, EventStatus.FAILED], processed_at__isnull=True
                ),
                name="event_status_matches_processed_at",
            ),
        ]

    @classmethod
    def record(cls, *, session, exercise_id, event_key, kind, source, payload=None, attempt=None):
        # Both callers hold the session lock until the counter and event are committed.
        session.last_event_sequence += 1
        session.save(update_fields=["last_event_sequence"])
        event = cls.objects.create(
            session=session,
            exercise_id=exercise_id,
            event_key=event_key,
            kind=kind,
            source=source,
            payload={} if payload is None else payload,
            attempt=attempt,
            sequence_number=session.last_event_sequence,
        )
        dispatch_after_commit(event.pk)
        return event
