"""Права API кабинета менеджера: суперпользователь или роль owner/admin/manager в текущей организации (BL-59).
Тренер — только когда включён вид тренера (BL-60), и только к своим эндпоинтам."""

from rest_framework.permissions import BasePermission

from users import site_access


def organization_of(request):
    return getattr(request, "organization", None)


class IsClubStaff(BasePermission):
    message = "Нужна роль сотрудника клуба."

    def has_permission(self, request, view):
        user = request.user
        if site_access.is_superuser(user):
            return True
        return bool(site_access.staff_roles(user, organization_of(request)))
