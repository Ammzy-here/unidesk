import os
from io import BytesIO
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone
from PIL import Image, UnidentifiedImageError

from .models import (
    Application,
    ApplicationAttachment,
    ApplicationStatusHistory,
    DepartmentAssignment,
)


DYNAMIC_FIELD_SCHEMAS = {
    'transcript': [
        {
            'name': 'enrollment_status',
            'label': 'Enrollment / Graduation Status',
            'type': 'select',
            'options': ['Current Student', 'Graduated / Alumni', 'Awaiting Final Result'],
            'required': True,
        },
        {
            'name': 'transcript_purpose',
            'label': 'Purpose of Transcript',
            'type': 'select',
            'options': ['Higher Studies / Admission', 'Employment Verification', 'Scholarship Application', 'Visa / Immigration', 'Personal Academic Record'],
            'required': True,
        },
        {
            'name': 'copies_requested',
            'label': 'Number of Copies',
            'type': 'select',
            'options': ['1 Copy', '2 Copies', '3 Copies', '4 Copies', '5 Copies'],
            'required': True,
        },
        {
            'name': 'sealed_envelope',
            'label': 'Sealed Official Envelope Required?',
            'type': 'select',
            'options': ['Yes - Sealed Envelope', 'No - Standard Copy'],
            'required': False,
        },
    ],
    'degree': [
        {
            'name': 'completion_status',
            'label': 'Program Completion / Graduation Year',
            'type': 'text',
            'placeholder': 'e.g., Completed Fall 2025 / Expected Spring 2026',
            'required': True,
        },
        {
            'name': 'document_purpose',
            'label': 'Document Purpose',
            'type': 'text',
            'placeholder': 'e.g., Employment, Higher Education, Embassy Attestation',
            'required': True,
        },
        {
            'name': 'collection_preference',
            'label': 'Preferred Mode of Collection',
            'type': 'select',
            'options': ['In-Person Office Collection', 'Authorized Representative Collection', 'University Dispatch (Verify Address)'],
            'required': False,
        },
    ],
    'academic_issue': [
        {
            'name': 'course_info',
            'label': 'Course Code & Course Title',
            'type': 'text',
            'placeholder': 'e.g., CS-304 Operating Systems',
            'required': True,
        },
        {
            'name': 'academic_term',
            'label': 'Exam / Academic Term',
            'type': 'text',
            'placeholder': 'e.g., Fall 2026 Finals / Midterm',
            'required': True,
        },
        {
            'name': 'instructor_section',
            'label': 'Instructor / Section (Optional)',
            'type': 'text',
            'placeholder': 'e.g., Section A - Dr. Tariq',
            'required': False,
        },
    ],
    'financial': [
        {
            'name': 'voucher_reference',
            'label': 'Fee Voucher / Challan Number',
            'type': 'text',
            'placeholder': 'e.g., CHL-2026-88341',
            'required': True,
        },
        {
            'name': 'amount_involved',
            'label': 'Amount & Payment Date (Optional)',
            'type': 'text',
            'placeholder': 'e.g., PKR 45,000 paid on 2026-11-20',
            'required': False,
        },
        {
            'name': 'payment_channel',
            'label': 'Payment Channel / Scholarship Name',
            'type': 'text',
            'placeholder': 'e.g., Bank Challan / Online Transfer / Merit Scholarship',
            'required': False,
        },
    ],
    'complaint': [
        {
            'name': 'incident_location',
            'label': 'Location / Facility / Portal Section',
            'type': 'text',
            'placeholder': 'e.g., Block B Room 204 / Student Portal',
            'required': False,
        },
        {
            'name': 'incident_date',
            'label': 'Date of Incident',
            'type': 'text',
            'placeholder': 'e.g., 2026-12-01',
            'required': False,
        },
        {
            'name': 'urgency_level',
            'label': 'Urgency Level',
            'type': 'select',
            'options': ['Standard', 'High Priority', 'Urgent'],
            'required': True,
        },
    ],
    'personal_info': [
        {
            'name': 'field_to_correct',
            'label': 'Record Field Needing Correction',
            'type': 'select',
            'options': ['Student Full Name', 'Father / Guardian Name', 'Date of Birth', 'National ID / CNIC', 'Contact Email / Phone', 'Other Record Field'],
            'required': True,
        },
        {
            'name': 'requested_value',
            'label': 'Correct Value to Update',
            'type': 'text',
            'placeholder': 'Enter exact spelling / value matching official ID',
            'required': True,
        },
    ],
    'general': [
        {
            'name': 'preferred_outcome',
            'label': 'Requested Action / Outcome',
            'type': 'text',
            'placeholder': 'Briefly specify what you need from the university office',
            'required': False,
        },
    ],
}

STATUS_DISPLAY_META = {
    Application.Status.SUBMITTED: {'badge': 'secondary', 'icon': 'send'},
    Application.Status.RECEIVED: {'badge': 'info', 'icon': 'inbox'},
    Application.Status.ASSIGNED: {'badge': 'info', 'icon': 'user-check'},
    Application.Status.UNDER_REVIEW: {'badge': 'primary', 'icon': 'search'},
    Application.Status.INVESTIGATION_IN_PROGRESS: {'badge': 'primary', 'icon': 'microscope'},
    Application.Status.ADDITIONAL_INFO_REQUIRED: {'badge': 'warning', 'icon': 'alert-circle'},
    Application.Status.FORWARDED_FOR_APPROVAL: {'badge': 'indigo', 'icon': 'forward'},
    Application.Status.APPROVED: {'badge': 'success', 'icon': 'check-circle-2'},
    Application.Status.RESOLUTION_PROPOSED: {'badge': 'teal', 'icon': 'lightbulb'},
    Application.Status.PROCESSING: {'badge': 'primary', 'icon': 'loader'},
    Application.Status.READY_FOR_COLLECTION: {'badge': 'success', 'icon': 'package-check'},
    Application.Status.RESOLVED: {'badge': 'success', 'icon': 'check-check'},
    Application.Status.COMPLETED: {'badge': 'dark-success', 'icon': 'award'},
    Application.Status.CLOSED: {'badge': 'dark', 'icon': 'archive'},
    Application.Status.REJECTED: {'badge': 'danger', 'icon': 'x-circle'},
}


def extract_dynamic_details(template_key: str, post_data) -> tuple[dict, list[str]]:
    """Extract and validate dynamic category-specific fields from POST data."""
    schema = DYNAMIC_FIELD_SCHEMAS.get(template_key, DYNAMIC_FIELD_SCHEMAS['general'])
    details = {}
    errors = []
    for field in schema:
        raw_val = (post_data.get(f'dyn_{field["name"]}') or '').strip()
        if field.get('required') and not raw_val:
            errors.append(f'{field["label"]} is required for this service category.')
        if raw_val and field['type'] == 'select' and raw_val not in field['options']:
            errors.append(f'Choose a listed option for {field["label"]}.')
        elif raw_val:
            details[field['label']] = raw_val
    return details, errors


def validate_uploaded_file(uploaded_file) -> None:
    """Validate extension, file size, and actual PDF/image content."""
    if not uploaded_file:
        return
    ext = os.path.splitext(uploaded_file.name)[1].lower()
    if ext not in settings.ALLOWED_UPLOAD_EXTENSIONS:
        raise ValidationError(
            f'"{uploaded_file.name}" has an unsupported file type. Allowed: PDF, JPG, JPEG, PNG.'
        )
    if uploaded_file.size > settings.MAX_UPLOAD_SIZE_BYTES:
        raise ValidationError(
            f'"{uploaded_file.name}" exceeds the {settings.MAX_UPLOAD_SIZE_MB} MB size limit.'
        )
    if uploaded_file.size == 0:
        raise ValidationError(f'"{uploaded_file.name}" appears to be empty.')

    uploaded_file.seek(0)
    header = uploaded_file.read(16)
    uploaded_file.seek(0)

    if ext == '.pdf':
        if not header.startswith(b'%PDF-'):
            raise ValidationError(f'"{uploaded_file.name}" is not a valid PDF document.')
    else:
        try:
            raw_bytes = uploaded_file.read()
            img = Image.open(BytesIO(raw_bytes))
            img.verify()
            uploaded_file.seek(0)
        except (UnidentifiedImageError, Exception):
            uploaded_file.seek(0)
            raise ValidationError(f'"{uploaded_file.name}" is not a valid image file.')


def save_validated_attachments(application, files, uploaded_by, is_additional=False) -> list[ApplicationAttachment]:
    """Validate every uploaded file before saving any attachment records."""
    if not files:
        return []
    if len(files) > 5:
        raise ValidationError('You may upload up to 5 files at a time.')
    for f in files:
        validate_uploaded_file(f)

    created = []
    for f in files:
        attachment = ApplicationAttachment.objects.create(
            application=application,
            uploaded_by=uploaded_by,
            file=f,
            original_filename=os.path.basename(f.name)[:255],
            file_size=f.size,
            content_type=getattr(f, 'content_type', '')[:100],
            is_additional_submission=is_additional,
        )
        created.append(attachment)
    return created


@transaction.atomic
def apply_status_transition(
    application: Application,
    *,
    new_status: str,
    actor,
    student_comment: str = '',
    internal_note: str = '',
    target_department=None,
    assigned_staff=None,
    assignment=False,
) -> Application:
    """Apply an auditable workflow status transition with role and self-approval checks."""
    application = Application.objects.select_for_update().get(pk=application.pk)
    if not (actor.is_staff_member or actor.is_admin_user) or not actor.can_access_application(application):
        raise ValidationError('This case is no longer assigned to your department.')
    previous_status = application.current_status
    keep_status = assignment and not new_status
    if keep_status:
        new_status = previous_status
        if previous_status == Application.Status.SUBMITTED:
            new_status = Application.Status.ASSIGNED if application.is_complaint else Application.Status.RECEIVED
    if assigned_staff and not (
        assigned_staff.is_active and assigned_staff.is_staff_member and target_department
        and assigned_staff.get_authorized_departments().filter(pk=target_department.pk).exists()
    ):
        raise ValidationError('Choose a staff member authorized for the receiving department.')
    student_comment = (student_comment or '').strip()
    internal_note = (internal_note or '').strip()

    # Enforce approval authorization and block self-approval by normal staff
    is_approval_decision = new_status in {Application.Status.APPROVED, Application.Status.REJECTED}
    if not keep_status and is_approval_decision and not actor.is_admin_user:
        if not getattr(actor, 'can_approve_requests', False):
            raise ValidationError(
                'Only university administrators or designated approvers can approve or reject requests.'
            )
        if application.forwarded_by_id == actor.id:
            raise ValidationError(
                'You cannot approve or decide an action that you forwarded for approval. '
                'Another authorized reviewer or administrator must complete the decision.'
            )

    if not keep_status and new_status == Application.Status.REJECTED and not student_comment:
        raise ValidationError('Please provide a student-visible explanation when rejecting a request.')

    if not keep_status and new_status == Application.Status.ADDITIONAL_INFO_REQUIRED and not student_comment:
        raise ValidationError('Please specify what additional information or documents the student must provide.')

    if new_status == Application.Status.FORWARDED_FOR_APPROVAL and target_department is None:
        raise ValidationError('Please select a department or approval office to forward this request to.')

    if not keep_status and new_status == Application.Status.FORWARDED_FOR_APPROVAL:
        if application.assigned_department_id:
            application.originating_department = application.assigned_department
        application.forwarded_by = actor
    elif not keep_status and previous_status == Application.Status.FORWARDED_FOR_APPROVAL and new_status in {
        Application.Status.APPROVED,
        Application.Status.REJECTED,
        *Application.TERMINAL_STATUSES,
    }:
        application.forwarded_by = None

    if target_department and (assignment or target_department != application.assigned_department):
        if assignment and new_status != Application.Status.FORWARDED_FOR_APPROVAL:
            application.originating_department = target_department
            if actor.is_admin_user:
                application.forwarded_by = None
        elif not application.originating_department_id:
            application.originating_department = application.assigned_department or target_department
        application.assignments.filter(completed_at__isnull=True).update(
            completed_at=timezone.now()
        )
        DepartmentAssignment.objects.create(
            application=application,
            department=target_department,
            assigned_by=actor,
            assigned_staff=assigned_staff,
            assignment_note=internal_note or student_comment or f'Routed on status {new_status}',
        )
        application.assigned_department = target_department

    if new_status in Application.TERMINAL_STATUSES:
        application.assignments.filter(completed_at__isnull=True).update(
            completed_at=timezone.now()
        )

    application.current_status = new_status
    application.save()

    ApplicationStatusHistory.objects.create(
        application=application,
        previous_status=previous_status,
        new_status=new_status,
        updated_by=actor,
        department_at_time=application.assigned_department,
        student_comment=student_comment or (f'Application assigned to {target_department.name} for internal processing.' if assignment else ''),
        internal_note=internal_note,
    )

    return application
