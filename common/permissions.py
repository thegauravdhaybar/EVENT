"""
Role permissions used by every app.

    #A  IsAdmin     -> admin panel APIs
    #S  IsSupplier  -> supplier app APIs
    #C  IsCustomer  -> customer app APIs (customers AND suppliers: every supplier
                       is also a customer and can switch to the customer view)

Use them on an APIView like this:

    permission_classes = [IsSupplier]
"""
from rest_framework.permissions import BasePermission


class HasRole(BasePermission):
    """Allow only logged in, active users whose role is in `allowed_roles`."""

    allowed_roles = ()
    message = "You do not have permission to use this API."

    def has_permission(self, request, view):
        user = request.user
        return bool(
            user
            and user.is_authenticated
            and user.is_active
            and user.role in self.allowed_roles
        )


class IsAdmin(HasRole):
    allowed_roles = ("ADMIN",)
    message = "Only admins can use this API."


class IsSupplier(HasRole):
    allowed_roles = ("SUPPLIER",)
    message = "Only suppliers can use this API."


class IsCustomer(HasRole):
    # A supplier is a customer who also applied to sell, so they keep every customer API.
    allowed_roles = ("CUSTOMER", "SUPPLIER")
    message = "Only customers can use this API."
