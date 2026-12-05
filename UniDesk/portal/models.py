import os
import uuid
from django.conf import settings
from django.db import IntegrityError, models, transaction
from django.db.models import Max
from django.utils import timezone


def attachment_upload_path(instance, filename: str) -> str:
    """Store uploaded files in a non-public folder keyed by reference number and UUID."""
    ext = os.path.splitext(filename)[1].lower()
    ref = instance.application.reference_number if instance.application_id else 'unassigned'
    return f'applications/{ref}/{uuid.uuid4().hex}{ext}'


class Department(models.Model):
    """University academic department or administrative processing office."""

    class DepartmentType(models.TextChoices):
        ADMIN_OFFICE = 'ADMIN_OFFICE', 'Administrative Office'
        ACADEMIC = 'ACADEMIC', 'Academic Department'

    name = models.CharField(max_length=120, unique=True)
    code = models.CharField(max_length=20, unique=True)
    department_type = models.CharField(
        max_length=20,
        choices=DepartmentType.choices,
        default=DepartmentType.ADMIN_OFFICE,
    )
    description = models.TextField(blank=True)
    contact_email = models.EmailField(blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['department_type', 'name']

    def __str__(self) -> str:
        return self.name


class ServiceCategory(models.Model):
    """Catalog of student services and complaint categories managed by administrators."""

    class CategoryGroup(models.TextChoices):
        ACADEMIC_DOCUMENTS = 'ACADEMIC_DOCUMENTS', 'Academic Documents'
        ACADEMIC_ISSUES = 'ACADEMIC_ISSUES', 'Academic Issues'
        FINANCIAL_ISSUES = 'FINANCIAL_ISSUES', 'Financial Issues'
        GENERAL_COMPLAINTS = 'GENERAL_COMPLAINTS', 'General Complaints'
        OTHER_SERVICES = 'OTHER_SERVICES', 'Other Services'

    class RequestKind(models.TextChoices):
        SERVICE = 'SERVICE', 'Service Application'
        COMPLAINT = 'COMPLAINT', 'Complaint'

    name = models.CharField(max_length=120, unique=True)
    slug = models.SlugField(max_length=140, unique=True)
    description = models.TextField()
    category_type = models.CharField(
        max_length=30,
        choices=CategoryGroup.choices,
        default=CategoryGroup.ACADEMIC_DOCUMENTS,
    )
    request_kind = models.CharField(
        max_length=20,
        choices=RequestKind.choices,
        default=RequestKind.SERVICE,
    )
    suggested_department = models.ForeignKey(
        Department,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='suggested_categories',
    )
    required_documents_hint = models.CharField(
        max_length=255,
        blank=True,
        help_text='Sample/guidance hint of documents typically helpful for this request.',
    )
    form_template_key = models.CharField(
        max_length=40,
        default='general',
        help_text='Controls contextual dynamic fields: transcript, degree, academic_issue, financial, complaint, personal_info, general.',
    )
    icon_name = models.CharField(max_length=40, default='file-text')
    is_active = models.BooleanField(default=True)
    display_order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ['category_type', 'display_order', 'name']
        verbose_name_plural = 'Service Categories'

    def __str__(self) -> str:
        return f'{self.name} ({self.get_category_type_display()})'


class ReferenceCounter(models.Model):
    """Per-year atomic sequence counter for unique application reference numbers."""

    year = models.PositiveIntegerField(unique=True)
    last_sequence = models.PositiveIntegerField(default=0)

    @classmethod
    def generate_next_reference(cls, year: int | None = None) -> str:
        target_year = year or timezone.now().year
        prefix = f'UNI-{target_year}-'
        with transaction.atomic():
            counter, _ = cls.objects.select_for_update().get_or_create(
                year=target_year,
                defaults={'last_sequence': 0},
            )
            existing_refs = (
                Application.objects.filter(reference_number__startswith=prefix)
                .values_list('reference_number', flat=True)
            )
            max_existing = counter.last_sequence
            for ref in existing_refs:
                tail = ref[len(prefix):]
                if tail.isdigit():
                    max_existing = max(max_existing, int(tail))
            next_seq = max_existing + 1
            counter.last_sequence = next_seq
            counter.save(update_fields=['last_sequence'])
            return f'{prefix}{next_seq:04d}'


class Application(models.Model):
    """Central service request or complaint submitted by an authenticated student."""

    class Status(models.TextChoices):
        SUBMITTED = 'SUBMITTED', 'Submitted'
        RECEIVED = 'RECEIVED', 'Received'
        UNDER_REVIEW = 'UNDER_REVIEW', 'Under Review'
        ADDITIONAL_INFO_REQUIRED = 'ADDITIONAL_INFO_REQUIRED', 'Additional Information Required'
        FORWARDED_FOR_APPROVAL = 'FORWARDED_FOR_APPROVAL', 'Forwarded for Approval'
        APPROVED = 'APPROVED', 'Approved'
        REJECTED = 'REJECTED', 'Rejected'
        PROCESSING = 'PROCESSING', 'Processing'
        READY_FOR_COLLECTION = 'READY_FOR_COLLECTION', 'Ready for Collection'
        COMPLETED = 'COMPLETED', 'Completed'
        ASSIGNED = 'ASSIGNED', 'Assigned'
        INVESTIGATION_IN_PROGRESS = 'INVESTIGATION_IN_PROGRESS', 'Investigation in Progress'
        RESOLUTION_PROPOSED = 'RESOLUTION_PROPOSED', 'Resolution Proposed'
        RESOLVED = 'RESOLVED', 'Resolved'
        CLOSED = 'CLOSED', 'Closed'

    PENDING_STATUSES = {Status.SUBMITTED, Status.RECEIVED, Status.ASSIGNED}
    UNDER_REVIEW_STATUSES = {
        Status.UNDER_REVIEW,
        Status.INVESTIGATION_IN_PROGRESS,
        Status.ADDITIONAL_INFO_REQUIRED,
        Status.FORWARDED_FOR_APPROVAL,
    }
    APPROVED_STATUSES = {
        Status.APPROVED,
        Status.PROCESSING,
        Status.READY_FOR_COLLECTION,
        Status.RESOLUTION_PROPOSED,
    }
    COMPLETED_STATUSES = {Status.COMPLETED, Status.RESOLVED, Status.CLOSED}
    TERMINAL_STATUSES = {Status.COMPLETED, Status.RESOLVED, Status.CLOSED, Status.REJECTED}

    SERVICE_TIMELINE_ORDER = [
        (Status.SUBMITTED, 'Application Submitted'),
        (Status.RECEIVED, 'Application Received'),
        (Status.UNDER_REVIEW, 'Under Review'),
        (Status.FORWARDED_FOR_APPROVAL, 'Forwarded for Approval'),
        (Status.APPROVED, 'Approved'),
        (Status.PROCESSING, 'Processing'),
        (Status.READY_FOR_COLLECTION, 'Ready for Collection'),
        (Status.COMPLETED, 'Completed'),
    ]

    COMPLAINT_TIMELINE_ORDER = [
        (Status.SUBMITTED, 'Complaint Submitted'),
        (Status.RECEIVED, 'Received by Administration'),
        (Status.ASSIGNED, 'Assigned to Department'),
        (Status.INVESTIGATION_IN_PROGRESS, 'Investigation in Progress'),
        (Status.RESOLUTION_PROPOSED, 'Resolution Proposed'),
        (Status.RESOLVED, 'Resolved'),
        (Status.CLOSED, 'Closed'),
    ]

    reference_number = models.CharField(max_length=30, unique=True, db_index=True, editable=False)
    student = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='applications',
    )
    service_category = models.ForeignKey(
        ServiceCategory,
        on_delete=models.PROTECT,
        related_name='applications',
    )

    # Applicant details captured at submission time
    student_name = models.CharField(max_length=150)
    registration_number = models.CharField(max_length=40)
    student_department = models.ForeignKey(
        Department,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='student_applications',
    )
    degree_program = models.CharField(max_length=120)
    semester = models.CharField(max_length=40, blank=True)
    contact_email = models.EmailField()
    phone_number = models.CharField(max_length=30, blank=True)

    # Request / complaint details
    subject = models.CharField(max_length=200)
    description = models.TextField()
    related_department = models.ForeignKey(
        Department,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='related_applications',
    )
    extra_details = models.JSONField(default=dict, blank=True)

    # Internal routing & workflow state
    assigned_department = models.ForeignKey(
        Department,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='assigned_applications',
    )
    originating_department = models.ForeignKey(
        Department,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='originating_applications',
    )
    forwarded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='forwarded_applications',
    )
    current_status = models.CharField(
        max_length=35,
        choices=Status.choices,
        default=Status.SUBMITTED,
        db_index=True,
    )
    is_complaint = models.BooleanField(default=False, db_index=True)

    submitted_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-submitted_at']

    def save(self, *args, **kwargs):
        if self.service_category_id and not self.pk:
            self.is_complaint = (
                self.service_category.request_kind == ServiceCategory.RequestKind.COMPLAINT
            )
        update_fields = kwargs.get('update_fields')
        if self.current_status in self.COMPLETED_STATUSES and not self.completed_at:
            self.completed_at = timezone.now()
            if update_fields is not None and 'completed_at' not in update_fields:
                kwargs['update_fields'] = [*update_fields, 'completed_at']
        elif self.current_status not in self.COMPLETED_STATUSES and self.completed_at:
            self.completed_at = None
            if update_fields is not None and 'completed_at' not in update_fields:
                kwargs['update_fields'] = [*update_fields, 'completed_at']

        if not self.reference_number:
            for _ in range(5):
                self.reference_number = ReferenceCounter.generate_next_reference()
                try:
                    with transaction.atomic():
                        return super().save(*args, **kwargs)
                except IntegrityError:
                    self.reference_number = ''
            raise IntegrityError('Unable to allocate a unique application reference number.')
        return super().save(*args, **kwargs)

    @property
    def latest_student_update(self):
        return (
            self.status_history.exclude(student_comment='')
            .select_related('updated_by', 'department_at_time')
            .first()
        )

    @property
    def latest_history_entry(self):
        return self.status_history.select_related('updated_by', 'department_at_time').first()

    @property
    def processing_hours(self) -> float | None:
        end_time = self.completed_at or timezone.now()
        if not self.submitted_at:
            return None
        delta = end_time - self.submitted_at
        return round(delta.total_seconds() / 3600.0, 1)

    def get_timeline_steps(self) -> list[dict]:
        """Build ordered progress timeline steps reflecting history and current status."""
        order = self.COMPLAINT_TIMELINE_ORDER if self.is_complaint else self.SERVICE_TIMELINE_ORDER
        reached_statuses = set(self.status_history.values_list('new_status', flat=True))
        reached_statuses.add(self.current_status)

        status_keys = [item[0] for item in order]
        current_index = None
        if self.current_status in status_keys:
            current_index = status_keys.index(self.current_status)
        else:
            for idx in range(len(status_keys) - 1, -1, -1):
                if status_keys[idx] in reached_statuses:
                    current_index = idx
                    break
            if current_index is None:
                current_index = 0

        steps = []
        for idx, (status_key, label) in enumerate(order):
            if self.current_status == self.Status.REJECTED:
                if status_key in reached_statuses or idx < current_index:
                    state = 'done'
                else:
                    state = 'upcoming'
            elif status_key == self.current_status:
                state = 'done' if status_key in self.COMPLETED_STATUSES else 'active'
            elif idx < current_index or status_key in reached_statuses:
                state = 'done'
            else:
                state = 'upcoming'
            steps.append({'status': status_key, 'label': label, 'state': state})
        return steps

    def __str__(self) -> str:
        return f'{self.reference_number} - {self.subject}'


class ApplicationAttachment(models.Model):
    """Supporting file attached to an application or follow-up response."""

    application = models.ForeignKey(
        Application,
        on_delete=models.CASCADE,
        related_name='attachments',
    )
    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='uploaded_attachments',
    )
    file = models.FileField(upload_to=attachment_upload_path)
    original_filename = models.CharField(max_length=255)
    file_size = models.PositiveIntegerField(default=0)
    content_type = models.CharField(max_length=100, blank=True)
    is_additional_submission = models.BooleanField(default=False)
    uploaded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-uploaded_at']

    @property
    def file_size_display(self) -> str:
        if self.file_size < 1024:
            return f'{self.file_size} B'
        if self.file_size < 1024 * 1024:
            return f'{self.file_size / 1024:.1f} KB'
        return f'{self.file_size / (1024 * 1024):.2f} MB'

    def __str__(self) -> str:
        return f'{self.original_filename} ({self.application.reference_number})'


class ApplicationStatusHistory(models.Model):
    """Immutable audit log of every status transition, student update, and internal note."""

    application = models.ForeignKey(
        Application,
        on_delete=models.CASCADE,
        related_name='status_history',
    )
    previous_status = models.CharField(
        max_length=35,
        choices=Application.Status.choices,
        blank=True,
    )
    new_status = models.CharField(max_length=35, choices=Application.Status.choices)
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='status_updates',
    )
    department_at_time = models.ForeignKey(
        Department,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='status_history_entries',
    )
    student_comment = models.TextField(blank=True)
    internal_note = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at', '-id']
        verbose_name_plural = 'Application Status Histories'

    def __str__(self) -> str:
        return f'{self.application.reference_number}: {self.previous_status} -> {self.new_status}'


class DepartmentAssignment(models.Model):
    """Internal departmental routing and completion tracking record."""

    application = models.ForeignKey(
        Application,
        on_delete=models.CASCADE,
        related_name='assignments',
    )
    department = models.ForeignKey(
        Department,
        on_delete=models.CASCADE,
        related_name='assignments',
    )
    assigned_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='assignments_created',
    )
    assigned_staff = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='staff_assignments',
    )
    assignment_note = models.TextField(blank=True)
    assigned_at = models.DateTimeField(auto_now_add=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-assigned_at', '-id']

    def __str__(self) -> str:
        return f'{self.application.reference_number} -> {self.department.name}'


class UniversityFAQ(models.Model):
    """Manageable university procedures and FAQ knowledge base for students and Gemini AI."""

    question = models.CharField(max_length=300)
    answer = models.TextField()
    related_department = models.ForeignKey(
        Department,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='faqs',
    )
    is_demo_data = models.BooleanField(
        default=True,
        help_text='Clearly indicates sample/demo guidance vs official institution policy.',
    )
    is_active = models.BooleanField(default=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['related_department__name', 'question']
        verbose_name = 'University FAQ'
        verbose_name_plural = 'University FAQs'

    def __str__(self) -> str:
        return self.question
