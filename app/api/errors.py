"""One shape for every error: {"error": {"code", "message"}}."""
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

MAX_BODY = 100_000

_CODES = {404: "not_found", 405: "method_not_allowed"}


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str, headers: dict | None = None):
        super().__init__(message)
        self.status, self.code, self.message, self.headers = status, code, message, headers


def body(code: str, message: str) -> dict:
    return {"error": {"code": code, "message": message}}


def not_found(what: str) -> ApiError:
    return ApiError(404, "not_found", f"{what} not found")


def install(api: FastAPI) -> None:
    @api.middleware("http")
    async def _size(request: Request, call_next):
        # The body is read before the key is checked: nobody may fill the memory.
        length = request.headers.get("content-length", "0")
        if "transfer-encoding" in request.headers or not length.isdecimal() or int(length) > MAX_BODY:
            return JSONResponse(body("too_large", f"Send at most {MAX_BODY} bytes, with Content-Length"), 413)
        return await call_next(request)

    @api.exception_handler(ApiError)
    async def _api_error(_request: Request, exc: ApiError):
        return JSONResponse(body(exc.code, exc.message), exc.status, headers=exc.headers)

    @api.exception_handler(HTTPException)
    async def _http(_request: Request, exc: HTTPException):
        return JSONResponse(body(_CODES.get(exc.status_code, "error"), str(exc.detail)),
                            exc.status_code, headers=exc.headers)

    @api.exception_handler(RequestValidationError)
    async def _invalid(_request: Request, exc: RequestValidationError):
        text = "; ".join(
            f"{'.'.join(str(p) for p in e['loc'][1:]) or e['loc'][0]}: {e['msg']}"
            for e in exc.errors()
        )
        return JSONResponse(body("invalid_request", text), 422)

    @api.exception_handler(Exception)
    async def _broken(_request: Request, _exc: Exception):
        # Starlette still raises it afterwards, so the traceback is in the log.
        return JSONResponse(body("internal_error", "Internal error, see the server log"), 500)
