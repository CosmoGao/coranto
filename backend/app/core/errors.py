from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

VALIDATION_MESSAGES = {
    "missing": "请填写此字段。",
    "string_too_short": "输入太短。",
    "too_short": "输入太短。",
    "string_too_long": "输入太长。",
    "too_long": "输入太长。",
    "string_pattern_mismatch": "格式不正确。",
    "int_parsing": "请输入整数。",
    "int_type": "请输入整数。",
    "greater_than_equal": "数值低于允许的范围。",
    "less_than_equal": "数值超出允许的范围。",
    "literal_error": "请选择有效选项。",
    "value_error": "请检查输入格式。",
}
HTTP_ERRORS = {
    404: ("NOT_FOUND", "找不到该资源。"),
    405: ("METHOD_NOT_ALLOWED", "此资源不支持该请求方法。"),
}


class AppError(Exception):
    def __init__(
        self,
        status: int,
        code: str,
        message: str,
        *,
        details: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.details = details or {}
        self.headers = headers


def error_response(request: Request, error: AppError) -> JSONResponse:
    return JSONResponse(
        {
            "error": {
                "code": error.code,
                "message": error.message,
                "details": error.details,
                "request_id": request.state.request_id,
            }
        },
        status_code=error.status,
        headers=error.headers,
    )


def add_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def handle_app_error(request: Request, error: AppError) -> JSONResponse:
        return error_response(request, error)

    @app.exception_handler(HTTPException)
    async def handle_http_error(request: Request, error: HTTPException) -> JSONResponse:
        code, message = HTTP_ERRORS.get(error.status_code, ("REQUEST_ERROR", "请求未能完成。"))
        return error_response(
            request, AppError(error.status_code, code, message, headers=error.headers)
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation(request: Request, error: RequestValidationError) -> JSONResponse:
        # 校验异常可能包含密码原文，仅从受信任的类型与字段位置生成提示。
        fields = {}
        for issue in error.errors():
            if len(issue["loc"]) == 2 and issue["type"] != "extra_forbidden":
                field = str(issue["loc"][-1])
                fields[field] = VALIDATION_MESSAGES.get(issue["type"], "请检查此字段。")
        return error_response(
            request,
            AppError(422, "VALIDATION_ERROR", "请检查输入后重试。", details={"fields": fields}),
        )
