from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied


class RoleRequiredMixin(LoginRequiredMixin):
    """Ensure the authenticated user holds one of the allowed UniDesk roles."""

    allowed_roles: tuple[str, ...] = ()

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return self.handle_no_permission()
        if request.user.is_superuser:
            return super().dispatch(request, *args, **kwargs)
        if self.allowed_roles and request.user.role not in self.allowed_roles:
            raise PermissionDenied('You do not have permission to access this workspace.')
        return super().dispatch(request, *args, **kwargs)


class StudentRequiredMixin(RoleRequiredMixin):
    allowed_roles = ('STUDENT',)


class StaffRequiredMixin(RoleRequiredMixin):
    allowed_roles = ('STAFF', 'ADMIN')


class AdminRequiredMixin(RoleRequiredMixin):
    allowed_roles = ('ADMIN',)
