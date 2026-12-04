# Application errors mapped to HTTP status codes at the API boundary.
class AppError(Exception):
    status_code = 400


class UnprocessableEntity(AppError):
    status_code = 422


class Forbidden(AppError):
    status_code = 403


class Conflict(AppError):
    status_code = 409


class NotFound(AppError):
    status_code = 404
