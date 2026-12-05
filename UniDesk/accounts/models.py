from django.contrib.auth.models import AbstractUser
from django.db import models


class User(AbstractUser):
    """Custom user account supporting Students, Department Staff, and University Administrators."""

    class Role(models.TextChoices):
        STUDENT = 'STUDENT', 'Student'
        STAFF = 'STAFF', 'Department Staff'
        ADMIN = 'ADMIN', 'University Administrator'

    full_name = models.CharField(max_length=150)
    email = models.EmailField(unique=True)
    registration_number = models.CharField(
        max_length=40,
        unique=True,
        null=True,
        blank=True,
        help_text='Student university registration number (e.g., REG-2026-0101).',
    )
    department = models.ForeignKey(
        'portal.Department',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='primary_users',
        help_text='Academic department for students or primary office for department staff.',
    )
    authorized_departments = models.ManyToManyField(
        'portal.Department',
        blank=True,
        related_name='authorized_staff',
        help_text='Additional departments this staff member is explicitly authorized to access.',
    )
    degree_program = models.CharField(max_length=120, blank=True)
    semester = models.CharField(max_length=40, blank=True)
    phone_number = models.CharField(max_length=30, blank=True)
    role = models.CharField(max_length=20, choices=Role.choices, default=Role.STUDENT)
    can_approve_requests = models.BooleanField(
        default=False,
        help_text='Authorizes department staff to approve or reject requests forwarded for approval.',
    )

    class Meta:
        ordering = ['full_name', 'username']

    def save(self, *args, **kwargs):
        if self.email:
            self.email = self.email.strip().lower()
        if self.registration_number is not None:
            cleaned_reg = self.registration_number.strip().upper()
            self.registration_number = cleaned_reg or None
        if self.full_name:
            parts = self.full_name.strip().split(' ', 1)
            self.first_name = parts[0][:150]
            self.last_name = (parts[1] if len(parts) > 1 else '')[:150]
        if self.is_superuser and self.role != self.Role.ADMIN:
            self.role = self.Role.ADMIN
        super().save(*args, **kwargs)

    @property
    def is_student(self) -> bool:
        return self.role == self.Role.STUDENT and not self.is_superuser

    @property
    def is_staff_member(self) -> bool:
        return self.role == self.Role.STAFF and not self.is_superuser

    @property
    def is_admin_user(self) -> bool:
        return self.role == self.Role.ADMIN or self.is_superuser

    def get_display_name(self) -> str:
        return self.full_name or self.get_full_name() or self.username

    def get_authorized_departments(self):
        from portal.models import Department

        if self.is_admin_user:
            return Department.objects.all()
        if self.is_staff_member:
            dept_ids = set(self.authorized_departments.values_list('id', flat=True))
            if self.department_id:
                dept_ids.add(self.department_id)
            return Department.objects.filter(id__in=dept_ids)
        return Department.objects.none()

    def can_access_application(self, application) -> bool:
        if self.is_admin_user:
            return True
        if self.is_student:
            return application.student_id == self.id
        if self.is_staff_member and application.assigned_department_id:
            return self.get_authorized_departments().filter(
                id=application.assigned_department_id
            ).exists()
        return False

    def __str__(self) -> str:
        return f'{self.get_display_name()} ({self.get_role_display()})'
