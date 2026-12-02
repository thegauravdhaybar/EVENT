"""
Every error from the API has the same shape, so the apps can show it easily:

    {
        "message": "Short text you can show to the user.",
        "errors": {"field_name": ["What is wrong with this field."]}
    }

`errors` is an empty object when the error is not about a specific field.
"""
from rest_framework import exceptions
from rest_framework.views import exception_handler


def _first_message(errors):
    """Find the first readable message inside DRF's nested error data."""
    if isinstance(errors, dict):
        for value in errors.values():
            return _first_message(value)
    if isinstance(errors, list) and errors:
        return _first_message(errors[0])
    return str(errors)


def api_exception_handler(exc, context):
    response = exception_handler(exc, context)
    if response is None:
        return None  # Unexpected server errors are handled by Django (500).

    data = response.data

    if isinstance(exc, exceptions.ValidationError):
        if isinstance(data, dict):
            errors = data
        else:
            errors = {"non_field_errors": data}
        message = _first_message(errors)
    else:
        errors = {}
        if isinstance(data, dict) and "detail" in data:
            message = str(data["detail"])
        else:
            message = _first_message(data)

    response.data = {"message": message, "errors": errors}
    return response
