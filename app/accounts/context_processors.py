from decouple import config


def frontend(request):
    return {"frontend_origin": config("CODELOOP_FRONTEND_ORIGIN", default="").rstrip("/")}
