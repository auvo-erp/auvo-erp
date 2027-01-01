"""Größe von Anfragen begrenzen, bevor ihr Inhalt im Speicher landet.

Die Anmeldung wird erst geprüft, wenn der Inhalt gelesen ist. Ohne Grenze könnte jeder mit großen
Anfragen den Speicher füllen. nginx begrenzt nur allgemein (60 MB, so groß sind Uploads).
"""

from fastapi import HTTPException, status
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from .auth.service import COOKIE_NAME

SMALL = 64 * 1024  # Anmeldung und alles ohne Sitzung
NORMAL = 5 * 1024 * 1024  # Angemeldete, außer Datei-Uploads

TOO_LARGE = "Anfrage ist zu groß"


def limit_for(request: Request) -> int | None:
    """Höchstgröße in Bytes, None für Uploads Angemeldeter (dort prüft die Route selbst)."""
    # Ob die Sitzung gilt, prüft erst die Route; hier geht es nur um den Speicher. Uploads
    # (multipart) liegen beim Lesen auf der Platte, nicht im Speicher.
    if request.url.path.startswith("/api/auth/") or COOKIE_NAME not in request.cookies:
        return SMALL
    if request.headers.get("content-type", "").lower().startswith("multipart/form-data"):
        return None
    return NORMAL


class BodyLimit:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        request = Request(scope)
        limit = limit_for(request)
        if limit is None:
            await self.app(scope, receive, send)
            return
        length = request.headers.get("content-length", "")
        if length.isdigit() and int(length) > limit:
            response = JSONResponse(
                {"detail": TOO_LARGE}, status_code=status.HTTP_413_CONTENT_TOO_LARGE
            )
            await response(scope, receive, send)
            return

        seen = 0

        async def counted() -> Message:
            # ohne oder mit falscher Längenangabe (stückweise gesendet)
            nonlocal seen
            message = await receive()
            if message["type"] == "http.request":
                seen += len(message.get("body", b""))
                if seen > limit:
                    raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, TOO_LARGE)
            return message

        await self.app(scope, counted, send)
