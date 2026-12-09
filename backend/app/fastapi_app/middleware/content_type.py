"""
Content-Type enforcement middleware.

Ensures state-changing requests on /api/* paths have
Content-Type: application/json (unless multipart or empty body).
"""

import re

from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

STATE_CHANGING_METHODS = {"POST", "PUT", "PATCH", "DELETE"}

# OAI-PMH requires a repository to accept a POST with a form-encoded body as
# well as a GET (protocol 2.0, section 3.1.1.2). The Library repository is
# anonymous and read-only, so a form post there changes nothing and carries no
# session. It is the one /api path that accepts a form body.
FORM_POST_PATHS = (re.compile(r"^/api/discover/[^/]+/library/oai$"),)

# ISO 18626, which interlibrary loan systems speak, is XML
# (routers/ill_systems.py). No session goes with it: the key is in the path.
XML_POST_PATHS = (re.compile(r"^/api/ill/iso18626/[^/]+/[^/]+$"),)


class ContentTypeMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        if request.method not in STATE_CHANGING_METHODS:
            return await call_next(request)

        path = request.url.path
        if not path.startswith("/api/"):
            return await call_next(request)

        content_type = request.headers.get("Content-Type", "")

        # Skip multipart/form-data (file uploads)
        if content_type.startswith("multipart/form-data"):
            return await call_next(request)

        if content_type.startswith("application/x-www-form-urlencoded") and any(
            pattern.match(path) for pattern in FORM_POST_PATHS
        ):
            return await call_next(request)

        if content_type.lower().startswith(("application/xml", "text/xml")) and any(
            pattern.match(path) for pattern in XML_POST_PATHS
        ):
            return await call_next(request)

        # Skip empty bodies (Content-Length: 0 or missing)
        content_length = request.headers.get("Content-Length")
        if content_length == "0" or (not content_length and not content_type):
            return await call_next(request)

        # Require application/json
        if not content_type.startswith("application/json"):
            return JSONResponse(
                status_code=415,
                content={
                    "error": {
                        "code": "unsupported_media_type",
                        "message": "Content-Type must be application/json",
                        "details": {},
                    }
                },
            )

        return await call_next(request)
