from django.contrib import admin
from django.contrib.auth.admin import UserAdmin

from .models import User


@admin.register(User)
class CustomUserAdmin(UserAdmin):
    list_display = ('username', 'full_name', 'email', 'role', 'department', 'registration_number', 'can_approve_requests', 'is_active')
    list_filter = ('role', 'department', 'can_approve_requests', 'is_active')
    search_fields = ('username', 'full_name', 'email', 'registration_number')
    fieldsets = UserAdmin.fieldsets + (
        (
            'UniDesk Profile & Role Permissions',
            {
                'fields': (
                    'full_name',
                    'role',
                    'registration_number',
                    'department',
                    'authorized_departments',
                    'degree_program',
                    'semester',
                    'phone_number',
                    'can_approve_requests',
                )
            },
        ),
    )
