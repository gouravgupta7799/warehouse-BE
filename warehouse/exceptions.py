from rest_framework import status
from rest_framework.exceptions import APIException
from rest_framework.views import exception_handler


class Conflict(APIException):
    """The request is valid but conflicts with current warehouse state."""

    status_code = status.HTTP_409_CONFLICT
    default_detail = "The warehouse state changed. Refresh and try again."
    default_code = "conflict"


def _first_message(data) -> str | None:
    """First human-readable message in a DRF error payload, prefixed by field."""
    for key, value in data.items():
        messages = value if isinstance(value, list) else [value]
        if messages and isinstance(messages[0], str):
            label = "" if key == "non_field_errors" else f"{key.replace('_', ' ').capitalize()}: "
            return f"{label}{messages[0]}"
    return None


def api_exception_handler(exc, context):
    """DRF default handler, plus a consistent top-level `detail` message.

    Field errors stay under their field names; the UI shows `detail` as the
    headline and field messages next to inputs.
    """
    response = exception_handler(exc, context)
    if response is not None and isinstance(response.data, dict) and "detail" not in response.data:
        response.data["detail"] = _first_message(response.data) or "Please correct the highlighted fields."
    elif response is not None and isinstance(response.data, list):
        response.data = {"detail": str(response.data[0]) if response.data else "Request failed."}
    return response
