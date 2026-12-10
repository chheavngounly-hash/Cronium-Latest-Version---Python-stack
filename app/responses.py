"""JSON response class matching Express' ``Content-Type: application/json; charset=utf-8``."""
from starlette.responses import JSONResponse as _JSONResponse


class JSONResponse(_JSONResponse):
    media_type = "application/json; charset=utf-8"
