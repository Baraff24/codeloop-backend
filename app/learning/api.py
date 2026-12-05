from collections.abc import Mapping
from io import BytesIO

from accounts.permissions import IsActiveAndVerified
from django.http import Http404
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from rest_framework import serializers
from rest_framework.authentication import SessionAuthentication
from rest_framework.exceptions import APIException, ParseError, ValidationError
from rest_framework.generics import GenericAPIView
from rest_framework.pagination import PageNumberPagination
from rest_framework.parsers import JSONParser
from rest_framework.permissions import IsAuthenticated

from .sessions import InvalidAnswer, LearningConflict, ResourceNotFound


class Conflict(APIException):
    status_code = 409
    default_code = "conflict"


class TutorJSONParser(JSONParser):
    def parse(self, stream, media_type=None, parser_context=None):
        limit = 32 * 1024
        data = stream.read(limit + 1)
        if len(data) > limit:
            raise ParseError("JSON request body exceeds 32 KiB.")
        return super().parse(BytesIO(data), media_type, parser_context)


class StrictSerializer(serializers.Serializer):
    def to_internal_value(self, data):
        if isinstance(data, Mapping):
            extra = sorted(set(data) - self.fields.keys())
            if extra:
                raise ValidationError({"unknown_fields": extra})
        return super().to_internal_value(data)


class TutorPagination(PageNumberPagination):
    page_size = 25


class TutorAccess:
    authentication_classes = [SessionAuthentication]
    permission_classes = [IsAuthenticated, IsActiveAndVerified]
    pagination_class = TutorPagination
    parser_classes = [TutorJSONParser]

    @method_decorator(never_cache)
    def dispatch(self, *args, **kwargs):
        return super().dispatch(*args, **kwargs)

    def handle_exception(self, exc):
        if isinstance(exc, ResourceNotFound):
            exc = Http404(str(exc))
        elif isinstance(exc, LearningConflict):
            exc = Conflict(str(exc))
        elif isinstance(exc, InvalidAnswer):
            exc = ValidationError({"answer": str(exc)})
        return super().handle_exception(exc)


class TutorView(TutorAccess, GenericAPIView):
    pass
