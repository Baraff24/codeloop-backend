from core.parsers import TutorJSONParser
from django.db import transaction
from django.db.models import OuterRef, Subquery
from django.shortcuts import get_object_or_404
from drf_spectacular.utils import extend_schema
from learning.models import LearningSession
from learning.services import (
    LearningConflict,
    get_active_exercise,
    get_locked_session,
    require_active,
)
from rest_framework import generics, status
from rest_framework.response import Response

from .models import EventSource, EventStatus, LearningEvent
from .serializers import (
    EventAcceptedSerializer,
    EventCreateSerializer,
    EventFilterSerializer,
    EventSerializer,
)


class OwnedEventQuery:
    def get_queryset(self):
        blocker = LearningEvent.objects.filter(
            session_id=OuterRef("session_id"),
            sequence_number__lt=OuterRef("sequence_number"),
            status=EventStatus.FAILED,
        ).values("id")[:1]
        return (
            LearningEvent.objects.filter(session__user=self.request.user)
            .select_related("decision__hint")
            .annotate(blocked_by_event_id=Subquery(blocker))
        )


class EventListAPI(OwnedEventQuery, generics.ListAPIView):
    parser_classes = [TutorJSONParser]
    serializer_class = EventSerializer

    @extend_schema(parameters=[EventFilterSerializer])
    def get(self, request, *args, **kwargs):
        filters = EventFilterSerializer(data=request.query_params)
        filters.is_valid(raise_exception=True)
        get_object_or_404(
            LearningSession, pk=filters.validated_data["session_id"], user=request.user
        )
        self.event_filters = filters.validated_data
        return super().get(request, *args, **kwargs)

    def get_queryset(self):
        return super().get_queryset().filter(**getattr(self, "event_filters", {}))

    @extend_schema(
        request=EventCreateSerializer,
        responses={
            200: EventAcceptedSerializer,
            202: EventAcceptedSerializer,
            400: None,
            404: None,
            409: None,
        },
    )
    @transaction.atomic
    def post(self, request):
        serializer = EventCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        session = get_locked_session(request.user, data["session_id"])
        existing = LearningEvent.objects.filter(
            session=session, source=EventSource.CLIENT, event_key=data["event_key"]
        ).first()
        if existing is not None:
            if (existing.exercise_id, existing.kind, existing.payload) != (
                data["exercise_id"],
                data["kind"],
                data["payload"],
            ):
                raise LearningConflict("This event key was already used with different input.")
            return Response(EventAcceptedSerializer(existing).data)

        require_active(session)
        get_active_exercise(session, data["exercise_id"])
        event = LearningEvent.record(
            session=session,
            exercise_id=data["exercise_id"],
            event_key=data["event_key"],
            kind=data["kind"],
            source=EventSource.CLIENT,
            payload=data["payload"],
        )
        return Response(EventAcceptedSerializer(event).data, status=status.HTTP_202_ACCEPTED)


class EventDetailAPI(OwnedEventQuery, generics.RetrieveAPIView):
    serializer_class = EventSerializer
