from rest_framework.permissions import BasePermission

from .models import Role


class HasRole(BasePermission):
    """Allow only authenticated, active users whose role is in `roles`."""

    roles: tuple[str, ...] = ()
    message = "Your role does not allow this action."

    def has_permission(self, request, view) -> bool:
        user = request.user
        return bool(user and user.is_authenticated and user.is_active and user.role in self.roles)


class IsAdmin(HasRole):
    roles = (Role.ADMIN,)
    message = "Only admins can manage users."


class IsTechnicianOrAdmin(HasRole):
    roles = (Role.TECHNICIAN, Role.ADMIN)
    message = "Only technicians and admins can load or unload pallets."


class IsAuditorOrAdmin(HasRole):
    roles = (Role.AUDITOR, Role.ADMIN)
    message = "Only auditors and admins can view the dashboard."
