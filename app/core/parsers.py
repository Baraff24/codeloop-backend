from io import BytesIO

from rest_framework.exceptions import ParseError
from rest_framework.parsers import JSONParser


class TutorJSONParser(JSONParser):
    def parse(self, stream, media_type=None, parser_context=None):
        limit = 32 * 1024
        data = stream.read(limit + 1)
        if len(data) > limit:
            raise ParseError("JSON request body exceeds 32 KiB.")
        return super().parse(BytesIO(data), media_type, parser_context)
