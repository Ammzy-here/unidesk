from django.contrib import admin

from .models import (
    Application,
    ApplicationAttachment,
    ApplicationStatusHistory,
    Department,
    DepartmentAssignment,
    ServiceCategory,
    UniversityFAQ,
)


@admin.register(Department)
class DepartmentAdmin(admin.ModelAdmin):
    list_display = ('name', 'code', 'department_type', 'is_active')
    list_filter = ('department_type', 'is_active')
    search_fields = ('name', 'code')


@admin.register(ServiceCategory)
class ServiceCategoryAdmin(admin.ModelAdmin):
    list_display = ('name', 'category_type', 'request_kind', 'suggested_department', 'is_active')
    list_filter = ('category_type', 'request_kind', 'is_active')
    search_fields = ('name', 'slug')
    prepopulated_fields = {'slug': ('name',)}


class AttachmentInline(admin.TabularInline):
    model = ApplicationAttachment
    extra = 0
    readonly_fields = ('original_filename', 'file_size', 'uploaded_at')


class HistoryInline(admin.TabularInline):
    model = ApplicationStatusHistory
    extra = 0
    readonly_fields = ('previous_status', 'new_status', 'updated_by', 'created_at')


@admin.register(Application)
class ApplicationAdmin(admin.ModelAdmin):
    list_display = ('reference_number', 'student_name', 'service_category', 'assigned_department', 'current_status', 'submitted_at')
    list_filter = ('current_status', 'assigned_department', 'is_complaint', 'service_category')
    search_fields = ('reference_number', 'student_name', 'registration_number', 'subject')
    readonly_fields = ('reference_number', 'submitted_at', 'updated_at')
    inlines = [AttachmentInline, HistoryInline]


@admin.register(DepartmentAssignment)
class DepartmentAssignmentAdmin(admin.ModelAdmin):
    list_display = ('application', 'department', 'assigned_by', 'assigned_at', 'completed_at')
    list_filter = ('department',)


@admin.register(UniversityFAQ)
class UniversityFAQAdmin(admin.ModelAdmin):
    list_display = ('question', 'related_department', 'is_demo_data', 'is_active', 'updated_at')
    list_filter = ('related_department', 'is_demo_data', 'is_active')
    search_fields = ('question', 'answer')
