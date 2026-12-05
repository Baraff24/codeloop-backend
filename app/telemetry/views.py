from django.db.models import OuterRef, Subquery
from django.shortcuts import get_object_or_404
from drf_spectacular.utils import extend_schema
from learning.api import TutorAccess
from learning.models import LearningSession
from rest_framework import generics, status
from rest_framework.response import Response

from .models import EventStatus, LearningEvent
from .serializers import (
    EventAcceptedSerializer,
    EventCreateSerializer,
    EventFilterSerializer,
    EventSerializer,
)
from .services import EventService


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


class EventListAPI(OwnedEventQuery, TutorAccess, generics.ListAPIView):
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
    def post(self, request):
        serializer = EventCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        event, created = EventService.record_client_event(request.user, serializer.validated_data)
        return Response(
            EventAcceptedSerializer(event).data,
            status=status.HTTP_202_ACCEPTED if created else status.HTTP_200_OK,
        )


class EventDetailAPI(OwnedEventQuery, TutorAccess, generics.RetrieveAPIView):
    serializer_class = EventSerializer
