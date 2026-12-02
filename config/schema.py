"""
Swagger / OpenAPI for this project (drf-spectacular).

Our views are plain APIViews with plain Serializers, so there is nothing to
annotate by hand. This schema class reads each view and:
  - finds the input serializer from the line  `XxxSerializer(data=request.data)`
    and shows its fields as the request body (Swagger "Try it out" works),
  - uses the view's docstring (the #A / #S / #C line) as the description,
  - groups APIs by role and app: "Admin #A · listings", "Supplier #S · payments" ...
Responses are shown as JSON objects; their exact fields are in each app's
ui_instructions/*.txt.
"""
import inspect
import re
import sys

from drf_spectacular.openapi import AutoSchema
from drf_spectacular.types import OpenApiTypes

INPUT_PATTERN = re.compile(r"(\w+Serializer)\(\s*data=request\.data")

ROLE_TAGS = {
    "admin": "Admin #A",
    "supplier": "Supplier #S",
    "customer": "Customer #C",
}


class ProjectAutoSchema(AutoSchema):
    def get_request_serializer(self):
        if self.method not in ("POST", "PUT", "PATCH"):
            return None
        handler = getattr(self.view, self.method.lower(), None)
        if handler is None:
            return None
        try:
            source = inspect.getsource(handler)
        except (OSError, TypeError):
            return None
        module = sys.modules[handler.__module__]
        serializer_class = None

        match = INPUT_PATTERN.search(source)
        if match:
            serializer_class = getattr(module, match.group(1), None)
        elif "self.input_serializer(" in source:
            # Shared base views (catalog, supplier status) keep the serializer in an attribute.
            serializer_class = self.view.input_serializer

        # Base views that read {"id"} first with self.get_item(request): add "id" to the body.
        if "self.get_item(" in source and hasattr(module, "IdInputSerializer"):
            id_serializer = module.IdInputSerializer
            if serializer_class is None:
                serializer_class = id_serializer
            elif not issubclass(serializer_class, id_serializer):
                serializer_class = type(f"{serializer_class.__name__}WithId", (id_serializer, serializer_class), {})
                serializer_class.__module__ = module.__name__
        return serializer_class() if serializer_class else None

    def get_response_serializers(self):
        return OpenApiTypes.OBJECT

    def get_tags(self):
        # /api/v1/<role or area>/...
        parts = self.path.strip("/").split("/")
        first = parts[2] if len(parts) > 2 else "other"
        app = self.view.__class__.__module__.split(".")[0]
        role = ROLE_TAGS.get(first, "Public / any user")
        return [f"{role} · {app}"]

    def get_serializer_name(self, serializer, direction):
        # Many apps have an "IdInputSerializer": prefix the app so names never clash.
        name = super().get_serializer_name(serializer, direction)
        app = serializer.__class__.__module__.split(".")[0]
        return "".join(part.title() for part in app.split("_")) + name
