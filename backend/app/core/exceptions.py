"""自定义异常"""


class ProductScoutException(Exception):
    status_code: int = 500
    detail: str = "Internal server error"

    def __init__(self, detail: str = None, status_code: int = None):
        if detail:
            self.detail = detail
        if status_code:
            self.status_code = status_code


class NotFoundException(ProductScoutException):
    status_code = 404
    detail = "Resource not found"


class UnauthorizedException(ProductScoutException):
    status_code = 401
    detail = "Unauthorized"


class RateLimitException(ProductScoutException):
    status_code = 429
    detail = "Too many requests"


class ExternalAPIException(ProductScoutException):
    status_code = 502
    detail = "External API error"