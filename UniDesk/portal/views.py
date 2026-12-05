from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Q
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_GET

from .forms import ApplicationSubmitForm, StudentAdditionalInfoForm
from .models import (
    Application,
    ApplicationAttachment,
    ApplicationStatusHistory,
    Department,
    ServiceCategory,
    UniversityFAQ,
)
from .utils import (
    DYNAMIC_FIELD_SCHEMAS,
    extract_dynamic_details,
    save_validated_attachments,
)


def landing_view(request):
    """Public landing page introducing UniDesk without exposing private student records."""
    categories = ServiceCategory.objects.filter(is_active=True).order_by('category_type', 'display_order')
    grouped_preview = {}
    for cat in categories:
        label = cat.get_category_type_display()
        grouped_preview.setdefault(label, []).append(cat)

    group_icons = {
        'Academic Documents': 'file-text',
        'Academic Issues': 'book-open-check',
        'Financial Issues': 'credit-card',
        'General Complaints': 'message-square-warning',
        'Other Services': 'layers',
    }
    service_summary = [
        {
            'label': label,
            'count': len(items),
            'icon': group_icons.get(label, 'folder'),
            'examples': ', '.join(c.name for c in items[:2]),
        }
        for label, items in grouped_preview.items()
    ]

    latest_app = None
    latest_steps = []
    if request.user.is_authenticated and request.user.is_student:
        latest_app = (
            Application.objects.filter(student=request.user)
            .select_related('service_category', 'assigned_department')
            .order_by('-updated_at')
            .first()
        )
        if latest_app:
            latest_steps = latest_app.get_timeline_steps()[:5]

    stats = {
        'services_count': categories.count(),
        'departments_count': Department.objects.filter(is_active=True).count(),
        'faqs_count': UniversityFAQ.objects.filter(is_active=True).count(),
    }
    return render(
        request,
        'portal/landing.html',
        {
            'grouped_preview': grouped_preview,
            'service_summary': service_summary,
            'latest_app': latest_app,
            'latest_steps': latest_steps,
            'stats': stats,
        },
    )


@login_required
def dashboard_redirect_view(request):
    if request.user.is_admin_user:
        return redirect('portal:admin_dashboard')
    if request.user.is_staff_member:
        return redirect('portal:staff_dashboard')
    return redirect('portal:student_dashboard')


def services_catalog_view(request):
    """Categorized public services directory linking directly into dynamic forms."""
    query = (request.GET.get('q') or '').strip()
    group_filter = (request.GET.get('group') or '').strip()

    categories = ServiceCategory.objects.filter(is_active=True).select_related('suggested_department')
    if query:
        categories = categories.filter(
            Q(name__icontains=query) | Q(description__icontains=query)
        )
    if group_filter:
        categories = categories.filter(category_type=group_filter)

    grouped = []
    for value, label in ServiceCategory.CategoryGroup.choices:
        items = [c for c in categories if c.category_type == value]
        if items:
            grouped.append({'key': value, 'label': label, 'items': items})

    return render(
        request,
        'portal/services.html',
        {
            'grouped_categories': grouped,
            'group_choices': ServiceCategory.CategoryGroup.choices,
            'query': query,
            'group_filter': group_filter,
        },
    )


@login_required
def student_dashboard_view(request):
    if request.user.is_admin_user:
        return redirect('portal:admin_dashboard')
    if request.user.is_staff_member:
        return redirect('portal:staff_dashboard')

    apps_qs = (
        Application.objects.filter(student=request.user)
        .select_related('service_category', 'assigned_department')
        .order_by('-submitted_at')
    )

    ref_search = (request.GET.get('q') or '').strip()
    status_filter = (request.GET.get('status') or '').strip()
    if ref_search:
        apps_qs = apps_qs.filter(
            Q(reference_number__icontains=ref_search)
            | Q(subject__icontains=ref_search)
            | Q(service_category__name__icontains=ref_search)
        )
    if status_filter:
        apps_qs = apps_qs.filter(current_status=status_filter)

    all_student_apps = Application.objects.filter(student=request.user)
    stats = {
        'total': all_student_apps.count(),
        'pending': all_student_apps.filter(current_status__in=Application.PENDING_STATUSES).count(),
        'under_review': all_student_apps.filter(current_status__in=Application.UNDER_REVIEW_STATUSES).count(),
        'approved': all_student_apps.filter(current_status__in=Application.APPROVED_STATUSES).count(),
        'completed': all_student_apps.filter(current_status__in=Application.COMPLETED_STATUSES).count(),
    }

    important_updates = (
        ApplicationStatusHistory.objects.filter(application__student=request.user)
        .exclude(student_comment='')
        .select_related('application', 'application__service_category', 'department_at_time', 'updated_by')
        .order_by('-created_at')[:6]
    )

    action_needed_apps = all_student_apps.filter(
        current_status=Application.Status.ADDITIONAL_INFO_REQUIRED
    ).select_related('service_category')

    return render(
        request,
        'portal/student_dashboard.html',
        {
            'applications': apps_qs[:15],
            'stats': stats,
            'important_updates': important_updates,
            'action_needed_apps': action_needed_apps,
            'ref_search': ref_search,
            'status_filter': status_filter,
            'status_choices': Application.Status.choices,
        },
    )


def _handle_request_submission(request, mode: str):
    """Shared handler for dynamic service applications and complaint submissions."""
    if not request.user.is_student:
        messages.info(
            request,
            'Applications and complaints can only be submitted from a Student account.',
        )
        return redirect('portal:dashboard_redirect')

    service_slug = (request.GET.get('service') or '').strip()
    initial = {}
    if service_slug:
        cat_match = ServiceCategory.objects.filter(slug=service_slug, is_active=True).first()
        if cat_match:
            initial['service_category'] = cat_match.id

    categories_meta = {
        str(cat.id): {
            'name': cat.name,
            'template_key': cat.form_template_key,
            'required_docs': cat.required_documents_hint,
            'request_kind': cat.request_kind,
            'suggested_dept': cat.suggested_department.name if cat.suggested_department else 'Central Administration Routing',
        }
        for cat in ServiceCategory.objects.filter(is_active=True).select_related('suggested_department')
    }

    if request.method == 'POST':
        form = ApplicationSubmitForm(request.POST, request.FILES, mode=mode, user=request.user)
        uploaded_files = request.FILES.getlist('attachments')
        if form.is_valid():
            category = form.cleaned_data['service_category']
            extra_details, dyn_errors = extract_dynamic_details(category.form_template_key, request.POST)
            if dyn_errors:
                for err in dyn_errors:
                    form.add_error(None, err)
            else:
                try:
                    with transaction.atomic():
                        application = form.save(commit=False)
                        application.student = request.user
                        application.is_complaint = (
                            category.request_kind == ServiceCategory.RequestKind.COMPLAINT
                        )
                        application.extra_details = extra_details
                        application.current_status = Application.Status.SUBMITTED
                        application.save()

                        save_validated_attachments(
                            application,
                            uploaded_files,
                            uploaded_by=request.user,
                            is_additional=False,
                        )

                        ApplicationStatusHistory.objects.create(
                            application=application,
                            previous_status='',
                            new_status=Application.Status.SUBMITTED,
                            updated_by=request.user,
                            student_comment=(
                                'Complaint submitted online and queued for administrative routing.'
                                if application.is_complaint
                                else 'Application submitted online and assigned a unique tracking reference.'
                            ),
                        )

                    messages.success(
                        request,
                        f'Submitted successfully! Your unique tracking reference is {application.reference_number}.',
                    )
                    return redirect(f'/applications/{application.reference_number}/?submitted=1')
                except ValidationError as exc:
                    for err in exc.messages:
                        form.add_error('attachments', err)
    else:
        form = ApplicationSubmitForm(mode=mode, user=request.user, initial=initial)

    template_name = (
        'portal/submit_complaint.html'
        if mode == 'complaint'
        else 'portal/submit_application.html'
    )
    return render(
        request,
        template_name,
        {
            'form': form,
            'mode': mode,
            'categories_meta': categories_meta,
            'dynamic_schemas': DYNAMIC_FIELD_SCHEMAS,
            'max_upload_mb': settings.MAX_UPLOAD_SIZE_MB,
        },
    )


@login_required
def submit_application_view(request):
    return _handle_request_submission(request, mode='service')


@login_required
def submit_complaint_view(request):
    return _handle_request_submission(request, mode='complaint')


@login_required
def track_applications_view(request):
    """Authenticated tracking lookup and history list scoped strictly to the logged-in user."""
    query = (request.GET.get('ref') or '').strip()
    status_filter = (request.GET.get('status') or '').strip()

    if request.user.is_admin_user:
        apps_qs = Application.objects.all()
    elif request.user.is_staff_member:
        apps_qs = Application.objects.filter(
            assigned_department__in=request.user.get_authorized_departments()
        )
    else:
        apps_qs = Application.objects.filter(student=request.user)

    apps_qs = apps_qs.select_related('service_category', 'assigned_department', 'student').order_by('-updated_at')

    if query:
        exact_match = apps_qs.filter(reference_number__iexact=query).first()
        if exact_match:
            if request.user.is_admin_user:
                return redirect('portal:admin_application_manage', reference_number=exact_match.reference_number)
            if request.user.is_staff_member:
                return redirect('portal:staff_application_process', reference_number=exact_match.reference_number)
            return redirect('portal:application_detail', reference_number=exact_match.reference_number)
        apps_qs = apps_qs.filter(
            Q(reference_number__icontains=query) | Q(subject__icontains=query)
        )

    if status_filter:
        apps_qs = apps_qs.filter(current_status=status_filter)

    return render(
        request,
        'portal/track_applications.html',
        {
            'applications': apps_qs,
            'query': query,
            'status_filter': status_filter,
            'status_choices': Application.Status.choices,
        },
    )


@login_required
def application_detail_view(request, reference_number: str):
    """Student-safe application tracking timeline, updates, and additional info upload."""
    application = get_object_or_404(
        Application.objects.select_related(
            'student',
            'service_category',
            'student_department',
            'related_department',
            'assigned_department',
        ),
        reference_number__iexact=reference_number,
    )

    if not request.user.can_access_application(application):
        raise PermissionDenied('You do not have permission to view this application.')

    if request.user.is_admin_user and request.GET.get('view') != 'student':
        return redirect('portal:admin_application_manage', reference_number=application.reference_number)
    if request.user.is_staff_member and request.GET.get('view') != 'student':
        return redirect('portal:staff_application_process', reference_number=application.reference_number)

    if request.method == 'POST' and request.user.is_student and application.student_id == request.user.id:
        if application.current_status in Application.TERMINAL_STATUSES:
            messages.error(request, 'This case is closed to further responses.')
            return redirect('portal:application_detail', reference_number=application.reference_number)
        info_form = StudentAdditionalInfoForm(request.POST, request.FILES)
        uploaded_files = request.FILES.getlist('attachments')
        if info_form.is_valid():
            response_msg = info_form.cleaned_data['response_message'].strip()
            try:
                with transaction.atomic():
                    application = Application.objects.select_for_update().get(pk=application.pk)
                    if application.current_status in Application.TERMINAL_STATUSES:
                        messages.error(request, 'This case is closed to further responses.')
                        return redirect('portal:application_detail', reference_number=application.reference_number)
                    saved_files = save_validated_attachments(
                        application,
                        uploaded_files,
                        uploaded_by=request.user,
                        is_additional=True,
                    )
                    prev_status = application.current_status
                    next_status = prev_status
                    if prev_status == Application.Status.ADDITIONAL_INFO_REQUIRED:
                        next_status = (
                            Application.Status.INVESTIGATION_IN_PROGRESS
                            if application.is_complaint
                            else Application.Status.UNDER_REVIEW
                        )
                        application.current_status = next_status
                        application.save(update_fields=['current_status', 'updated_at'])

                    file_note = (
                        f' ({len(saved_files)} additional document(s) attached)'
                        if saved_files
                        else ''
                    )
                    ApplicationStatusHistory.objects.create(
                        application=application,
                        previous_status=prev_status,
                        new_status=next_status,
                        updated_by=request.user,
                        department_at_time=application.assigned_department,
                        student_comment=f'Student response{file_note}: {response_msg}',
                    )
                messages.success(
                    request,
                    'Your response and supporting documents have been submitted to the reviewing department.',
                )
                return redirect('portal:application_detail', reference_number=application.reference_number)
            except ValidationError as exc:
                for err in exc.messages:
                    info_form.add_error('attachments', err)
    else:
        info_form = StudentAdditionalInfoForm()

    # Important: Students never see internal_note; template only accesses public fields.
    history_entries = (
        application.status_history.select_related('updated_by', 'department_at_time')
        .order_by('-created_at', '-id')
    )
    attachments = application.attachments.select_related('uploaded_by').order_by('-uploaded_at')
    timeline_steps = application.get_timeline_steps()

    return render(
        request,
        'portal/application_detail.html',
        {
            'application': application,
            'history_entries': history_entries,
            'attachments': attachments,
            'timeline_steps': timeline_steps,
            'info_form': info_form,
            'just_submitted': request.GET.get('submitted') == '1',
            'can_respond': (
                request.user.id == application.student_id
                and application.current_status not in Application.TERMINAL_STATUSES
            ),
        },
    )


@login_required
@require_GET
def download_attachment_view(request, reference_number: str, attachment_id: int):
    """Serve private attachments only to the owning student, authorized dept staff, or admins."""
    attachment = get_object_or_404(
        ApplicationAttachment.objects.select_related('application', 'application__assigned_department'),
        id=attachment_id,
        application__reference_number__iexact=reference_number,
    )
    if not request.user.can_access_application(attachment.application):
        raise PermissionDenied('You do not have permission to download this document.')

    try:
        file_handle = attachment.file.open('rb')
    except FileNotFoundError as exc:
        raise Http404('Document file could not be located on storage.') from exc

    response = FileResponse(
        file_handle,
        as_attachment=True,
        filename=attachment.original_filename,
    )
    response['X-Content-Type-Options'] = 'nosniff'
    return response
