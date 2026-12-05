from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from .forms import DepartmentAssignForm, StaffStatusUpdateForm
from .models import Application, ApplicationStatusHistory, Department, ServiceCategory
from .utils import apply_status_transition


def _require_staff_or_admin(user):
    if not (user.is_staff_member or user.is_admin_user):
        raise PermissionDenied('Department Staff privileges are required to access this workspace.')


@login_required
def staff_dashboard_view(request):
    _require_staff_or_admin(request.user)
    authorized_depts = request.user.get_authorized_departments()

    base_qs = Application.objects.filter(
        assigned_department__in=authorized_depts
    ).select_related('service_category', 'assigned_department', 'student')

    stage = (request.GET.get('stage') or 'all').strip()
    dept_filter = (request.GET.get('department') or '').strip()
    category_filter = (request.GET.get('category') or '').strip()
    query = (request.GET.get('q') or '').strip()

    apps_qs = base_qs
    if dept_filter and dept_filter.isdigit():
        apps_qs = apps_qs.filter(assigned_department_id=int(dept_filter))
    if category_filter and category_filter.isdigit():
        apps_qs = apps_qs.filter(service_category_id=int(category_filter))
    if query:
        apps_qs = apps_qs.filter(
            Q(reference_number__icontains=query)
            | Q(student_name__icontains=query)
            | Q(registration_number__icontains=query)
            | Q(subject__icontains=query)
        )

    if stage == 'pending':
        apps_qs = apps_qs.filter(current_status__in=Application.PENDING_STATUSES)
    elif stage == 'review':
        apps_qs = apps_qs.filter(
            current_status__in={
                Application.Status.UNDER_REVIEW,
                Application.Status.INVESTIGATION_IN_PROGRESS,
                Application.Status.ADDITIONAL_INFO_REQUIRED,
            }
        )
    elif stage == 'approval':
        apps_qs = apps_qs.filter(current_status=Application.Status.FORWARDED_FOR_APPROVAL)
    elif stage == 'processing':
        apps_qs = apps_qs.filter(current_status__in=Application.APPROVED_STATUSES)
    elif stage == 'completed':
        apps_qs = apps_qs.filter(current_status__in=Application.TERMINAL_STATUSES)

    stats = {
        'total': base_qs.count(),
        'pending': base_qs.filter(current_status__in=Application.PENDING_STATUSES).count(),
        'under_review': base_qs.filter(
            current_status__in={
                Application.Status.UNDER_REVIEW,
                Application.Status.INVESTIGATION_IN_PROGRESS,
                Application.Status.ADDITIONAL_INFO_REQUIRED,
            }
        ).count(),
        'awaiting_approval': base_qs.filter(
            current_status=Application.Status.FORWARDED_FOR_APPROVAL
        ).count(),
        'processing_ready': base_qs.filter(current_status__in=Application.APPROVED_STATUSES).count(),
        'completed': base_qs.filter(current_status__in=Application.TERMINAL_STATUSES).count(),
    }

    return render(
        request,
        'portal/staff/dashboard.html',
        {
            'applications': apps_qs.order_by('-updated_at'),
            'authorized_departments': authorized_depts,
            'categories': ServiceCategory.objects.filter(is_active=True),
            'stats': stats,
            'stage': stage,
            'dept_filter': dept_filter,
            'category_filter': category_filter,
            'query': query,
        },
    )


@login_required
def staff_application_process_view(request, reference_number: str):
    _require_staff_or_admin(request.user)
    application = get_object_or_404(
        Application.objects.select_related(
            'student',
            'service_category',
            'student_department',
            'related_department',
            'assigned_department',
            'originating_department',
            'forwarded_by',
        ),
        reference_number__iexact=reference_number,
    )
    if not request.user.can_access_application(application):
        raise PermissionDenied(
            'You can only access applications assigned to your authorized departments.'
        )

    status_form = StaffStatusUpdateForm(application=application, user=request.user)
    transfer_form = DepartmentAssignForm(
        application=application, auto_id="id_assignment_%s",
        initial={'department': application.assigned_department_id}
    )

    can_decide_approval = (
        request.user.is_admin_user
        or (
            getattr(request.user, 'can_approve_requests', False)
            and application.forwarded_by_id != request.user.id
        )
    )

    if request.method == 'POST':
        action_type = request.POST.get('action_type', 'status_update')

        if action_type == 'transfer_department':
            transfer_form = DepartmentAssignForm(request.POST, application=application, auto_id="id_assignment_%s")
            if transfer_form.is_valid():
                target_dept = transfer_form.cleaned_data['department']
                assigned_staff = transfer_form.cleaned_data['assigned_staff']
                new_status = transfer_form.cleaned_data['new_status'] or None
                student_comment = transfer_form.cleaned_data['student_comment']
                assignment_note = transfer_form.cleaned_data['assignment_note']
                try:
                    application = apply_status_transition(
                        application,
                        target_department=target_dept,
                        actor=request.user,
                        assigned_staff=assigned_staff,
                        internal_note=assignment_note,
                        assignment=True,
                        student_comment=student_comment,
                        new_status=new_status,
                    )
                except ValidationError as exc:
                    transfer_form.add_error(None, exc)
                else:
                    messages.success(
                        request,
                        f'Application {application.reference_number} transferred to {target_dept.name}.',
                    )
                    return redirect('portal:staff_dashboard')

        elif action_type == 'complete_stage':
            open_assignments = application.assignments.filter(
                department__in=request.user.get_authorized_departments(),
                completed_at__isnull=True,
            )
            updated_count = open_assignments.update(completed_at=timezone.now())
            note = (request.POST.get('stage_note') or '').strip()
            ApplicationStatusHistory.objects.create(
                application=application,
                previous_status=application.current_status,
                new_status=application.current_status,
                updated_by=request.user,
                department_at_time=application.assigned_department,
                student_comment=(request.POST.get('stage_public_comment') or '').strip(),
                internal_note=note or f'Department processing stage marked completed by {request.user.get_display_name()}.',
            )
            application.save(update_fields=['updated_at'])
            messages.success(
                request,
                f'Marked department processing stage as completed ({updated_count} assignment record updated).'
                if updated_count
                else 'Department stage completion note recorded.',
            )
            return redirect('portal:staff_application_process', reference_number=application.reference_number)

        elif action_type == 'note_only':
            student_comment = (request.POST.get('student_comment') or '').strip()
            internal_note = (request.POST.get('internal_note') or '').strip()
            if not student_comment and not internal_note:
                messages.error(request, 'Please enter either a student-visible comment or an internal note.')
            else:
                ApplicationStatusHistory.objects.create(
                    application=application,
                    previous_status=application.current_status,
                    new_status=application.current_status,
                    updated_by=request.user,
                    department_at_time=application.assigned_department,
                    student_comment=student_comment,
                    internal_note=internal_note,
                )
                application.save(update_fields=['updated_at'])
                messages.success(request, 'Processing update recorded.')
            return redirect('portal:staff_application_process', reference_number=application.reference_number)

        else:
            status_form = StaffStatusUpdateForm(request.POST, application=application, user=request.user)
            if status_form.is_valid():
                new_status = status_form.cleaned_data['new_status']
                target_dept = status_form.cleaned_data['target_department']
                student_comment = status_form.cleaned_data['student_comment']
                internal_note = status_form.cleaned_data['internal_note']

                try:
                    application = apply_status_transition(
                        application,
                        new_status=new_status,
                        actor=request.user,
                        student_comment=student_comment,
                        internal_note=internal_note,
                        target_department=target_dept,
                    )
                    messages.success(
                        request,
                        f'Status updated to {application.get_current_status_display()}.',
                    )
                    if target_dept and not request.user.can_access_application(application):
                        return redirect('portal:staff_dashboard')
                    return redirect(
                        'portal:staff_application_process',
                        reference_number=application.reference_number,
                    )
                except ValidationError as exc:
                    for err in exc.messages:
                        status_form.add_error(None, err)

    history_entries = application.status_history.select_related(
        'updated_by', 'department_at_time'
    ).order_by('-created_at', '-id')
    attachments = application.attachments.select_related('uploaded_by').order_by('-uploaded_at')
    assignments = application.assignments.select_related(
        'department', 'assigned_by', 'assigned_staff'
    ).order_by('-assigned_at')

    return render(
        request,
        'portal/staff/application_process.html',
        {
            'application': application,
            'status_form': status_form,
            'transfer_form': transfer_form,
            'history_entries': history_entries,
            'attachments': attachments,
            'assignments': assignments,
            'timeline_steps': application.get_timeline_steps(),
            'can_decide_approval': can_decide_approval,
            'departments': Department.objects.filter(is_active=True),
        },
    )
