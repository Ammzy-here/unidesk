from datetime import timedelta
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Count, Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from accounts.models import User
from .forms import (
    AdminCaseManageForm,
    DashboardDateForm,
    DepartmentAssignForm,
    DepartmentForm,
    ServiceCategoryForm,
    StaffAccountForm,
    StaffStatusUpdateForm,
    UniversityFAQForm,
)
from .models import Application, ApplicationStatusHistory, Department, ServiceCategory, UniversityFAQ
from .utils import apply_status_transition


def _require_admin(user):
    if not user.is_admin_user:
        raise PermissionDenied('University Administrator privileges are required.')


def _resolve_admin_instance(model_cls, raw_id, *, strict: bool = False, **filters):
    """Safely look up an optional instance ID without crashing on non-numeric input."""
    cleaned = str(raw_id or '').strip()
    if not cleaned:
        return None
    if not cleaned.isdigit():
        if strict:
            raise Http404('Invalid record identifier.')
        return None
    return get_object_or_404(model_cls, id=int(cleaned), **filters)


@login_required
def admin_dashboard_view(request):
    _require_admin(request.user)

    all_apps = Application.objects.all()
    completed_qs = all_apps.filter(completed_at__isnull=False)
    total_completed = completed_qs.count()
    avg_hours = None
    if total_completed:
        total_seconds = sum(
            max(0, (app.completed_at - app.submitted_at).total_seconds())
            for app in completed_qs.only('submitted_at', 'completed_at')
        )
        avg_hours = round((total_seconds / total_completed) / 3600.0, 1)

    stats = {
        'total': all_apps.count(),
        'pending': all_apps.filter(current_status__in=Application.PENDING_STATUSES).count(),
        'under_review': all_apps.filter(current_status__in=Application.UNDER_REVIEW_STATUSES).count(),
        'approved': all_apps.filter(current_status__in=Application.APPROVED_STATUSES).count(),
        'rejected': all_apps.filter(current_status=Application.Status.REJECTED).count(),
        'open_complaints': all_apps.filter(is_complaint=True).exclude(
            current_status__in=Application.TERMINAL_STATUSES
        ).count(),
        'completed': all_apps.filter(current_status__in=Application.COMPLETED_STATUSES).count(),
        'unassigned': all_apps.filter(assigned_department__isnull=True).count(),
        'avg_processing_hours': avg_hours,
    }

    apps_qs = all_apps.select_related(
        'service_category',
        'service_category__suggested_department',
        'assigned_department',
        'related_department',
        'student',
    ).order_by('-submitted_at')

    category_filter = (request.GET.get('category') or '').strip()
    dept_filter = (request.GET.get('department') or '').strip()
    status_filter = (request.GET.get('status') or '').strip()
    date_from = (request.GET.get('date_from') or '').strip()
    date_to = (request.GET.get('date_to') or '').strip()
    query = (request.GET.get('q') or '').strip()

    if category_filter and category_filter.isdigit():
        apps_qs = apps_qs.filter(service_category_id=int(category_filter))
    if dept_filter == 'unassigned':
        apps_qs = apps_qs.filter(assigned_department__isnull=True)
    elif dept_filter and dept_filter.isdigit():
        apps_qs = apps_qs.filter(assigned_department_id=int(dept_filter))
    if status_filter:
        apps_qs = apps_qs.filter(current_status=status_filter)
    date_form = DashboardDateForm(request.GET)
    if date_form.is_valid():
        if date_form.cleaned_data['date_from']:
            apps_qs = apps_qs.filter(submitted_at__date__gte=date_form.cleaned_data['date_from'])
        if date_form.cleaned_data['date_to']:
            apps_qs = apps_qs.filter(submitted_at__date__lte=date_form.cleaned_data['date_to'])
    else:
        apps_qs = apps_qs.none()
    if query:
        apps_qs = apps_qs.filter(
            Q(reference_number__icontains=query)
            | Q(student_name__icontains=query)
            | Q(registration_number__icontains=query)
            | Q(subject__icontains=query)
        )

    dept_stats = list(
        Department.objects.filter(is_active=True).annotate(
            active_count=Count(
                'assigned_applications',
                filter=~Q(assigned_applications__current_status__in=Application.TERMINAL_STATUSES),
            ),
            completed_count=Count(
                'assigned_applications',
                filter=Q(assigned_applications__current_status__in=Application.COMPLETED_STATUSES),
            ),
        ).order_by('-active_count', 'name')
    )
    max_dept_active = max([10, *(d.active_count for d in dept_stats)])

    return render(
        request,
        'portal/admin/dashboard.html',
        {
            'applications': apps_qs,
            'stats': stats,
            'dept_stats': dept_stats,
            'max_dept_active': max_dept_active,
            'categories': ServiceCategory.objects.filter(is_active=True),
            'departments': Department.objects.filter(is_active=True),
            'status_choices': Application.Status.choices,
            'date_form': date_form,
            'filters': {
                'category': category_filter,
                'department': dept_filter,
                'status': status_filter,
                'date_from': date_from,
                'date_to': date_to,
                'q': query,
            },
        },
    )


@login_required
def admin_application_manage_view(request, reference_number: str):
    _require_admin(request.user)
    application = get_object_or_404(
        Application.objects.select_related(
            'student',
            'service_category',
            'service_category__suggested_department',
            'student_department',
            'related_department',
            'assigned_department',
            'originating_department',
            'forwarded_by',
        ),
        reference_number__iexact=reference_number,
    )

    suggested_department = application.related_department or application.service_category.suggested_department
    latest_open_assignment = application.assignments.filter(completed_at__isnull=True).first()
    current_staff_id = latest_open_assignment.assigned_staff_id if latest_open_assignment else None
    default_dept_id = (
        application.assigned_department_id
        or application.related_department_id
        or application.service_category.suggested_department_id
    )

    assign_form = DepartmentAssignForm(
        application=application,
        auto_id="id_assignment_%s",
        initial={'department': default_dept_id},
    )
    status_form = StaffStatusUpdateForm(application=application, user=request.user)
    manage_form = AdminCaseManageForm(
        application=application,
        initial={
            'department': default_dept_id,
            'assigned_staff': current_staff_id,
        },
    )

    if request.method == 'POST':
        action_type = request.POST.get('action_type', 'manage_case')
        next_raw = (request.POST.get('next') or '').strip()
        dashboard_redirect_target = None
        if next_raw == 'dashboard':
            dashboard_redirect_target = 'portal:admin_dashboard'
        elif (
            next_raw.startswith('/admin-portal/')
            and url_has_allowed_host_and_scheme(
                next_raw, allowed_hosts={request.get_host()}, require_https=request.is_secure()
            )
        ):
            dashboard_redirect_target = next_raw

        if action_type == 'manage_case':
            manage_form = AdminCaseManageForm(request.POST, application=application)
            if manage_form.is_valid():
                dept = manage_form.cleaned_data['department']
                assigned_staff = manage_form.cleaned_data['assigned_staff']
                new_status = manage_form.cleaned_data['new_status'] or ''
                student_comment = (manage_form.cleaned_data['student_comment'] or '').strip()
                internal_note = (manage_form.cleaned_data['internal_note'] or '').strip()

                assigned_staff_id = assigned_staff.pk if assigned_staff else None
                dept_changed = bool(dept and dept.pk != application.assigned_department_id)
                staff_changed = bool(dept and assigned_staff_id != current_staff_id)
                should_assign = bool(
                    dept and (dept_changed or staff_changed or application.assigned_department_id is None)
                )
                status_changed = bool(new_status and new_status != application.current_status)

                if should_assign:
                    try:
                        application = apply_status_transition(
                            application,
                            target_department=dept,
                            actor=request.user,
                            assigned_staff=assigned_staff,
                            internal_note=internal_note,
                            assignment=True,
                            student_comment=student_comment,
                            new_status=new_status if status_changed else None,
                        )
                    except ValidationError as exc:
                        for err in exc.messages:
                            manage_form.add_error(None, err)
                    else:
                        messages.success(
                            request,
                            f'{application.reference_number} assigned to {dept.name} (Status: {application.get_current_status_display()}).',
                        )
                        return redirect('portal:admin_application_manage', reference_number=application.reference_number)
                elif status_changed:
                    forward_dept = (
                        dept if new_status == Application.Status.FORWARDED_FOR_APPROVAL else None
                    )
                    try:
                        application = apply_status_transition(
                            application,
                            new_status=new_status,
                            actor=request.user,
                            student_comment=student_comment,
                            internal_note=internal_note,
                            target_department=forward_dept,
                        )
                    except ValidationError as exc:
                        for err in exc.messages:
                            manage_form.add_error(None, err)
                    else:
                        messages.success(
                            request,
                            f'Updated {application.reference_number} to {application.get_current_status_display()}.',
                        )
                        return redirect('portal:admin_application_manage', reference_number=application.reference_number)
                elif student_comment or internal_note:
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
                    messages.success(request, 'Update recorded in application history.')
                    return redirect('portal:admin_application_manage', reference_number=application.reference_number)
                else:
                    messages.info(
                        request,
                        'No changes detected. Choose a department, update status, or enter a note.',
                    )

        elif action_type == 'assign':
            assign_form = DepartmentAssignForm(request.POST, application=application, auto_id="id_assignment_%s")
            if assign_form.is_valid():
                dept = assign_form.cleaned_data['department']
                assigned_staff = assign_form.cleaned_data['assigned_staff']
                new_status = assign_form.cleaned_data['new_status'] or None
                student_comment = assign_form.cleaned_data['student_comment']
                assignment_note = assign_form.cleaned_data['assignment_note']
                try:
                    application = apply_status_transition(
                        application,
                        target_department=dept,
                        actor=request.user,
                        assigned_staff=assigned_staff,
                        internal_note=assignment_note,
                        assignment=True,
                        student_comment=student_comment,
                        new_status=new_status,
                    )
                except ValidationError as exc:
                    if dashboard_redirect_target:
                        messages.error(request, ' '.join(exc.messages))
                        return redirect(dashboard_redirect_target)
                    assign_form.add_error(None, exc)
                else:
                    messages.success(
                        request,
                        f'{application.reference_number} assigned to {dept.name} (Status: {application.get_current_status_display()}).',
                    )
                    if dashboard_redirect_target:
                        return redirect(dashboard_redirect_target)
                    return redirect('portal:admin_application_manage', reference_number=application.reference_number)
            elif dashboard_redirect_target:
                messages.error(request, 'Please select a valid department to assign.')
                return redirect(dashboard_redirect_target)

        elif action_type == 'status_update':
            status_form = StaffStatusUpdateForm(request.POST, application=application, user=request.user)
            if status_form.is_valid():
                try:
                    application = apply_status_transition(
                        application,
                        new_status=status_form.cleaned_data['new_status'],
                        actor=request.user,
                        student_comment=status_form.cleaned_data['student_comment'],
                        internal_note=status_form.cleaned_data['internal_note'],
                        target_department=status_form.cleaned_data['target_department'],
                    )
                    messages.success(
                        request,
                        f'Updated status to {application.get_current_status_display()}.',
                    )
                    return redirect('portal:admin_application_manage', reference_number=application.reference_number)
                except ValidationError as exc:
                    for err in exc.messages:
                        status_form.add_error(None, err)

        elif action_type == 'note_only':
            student_comment = (request.POST.get('student_comment') or '').strip()
            internal_note = (request.POST.get('internal_note') or '').strip()
            if not student_comment and not internal_note:
                messages.error(request, 'Please enter a student-visible update or an internal note.')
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
                messages.success(request, 'Update recorded in application history.')
            return redirect('portal:admin_application_manage', reference_number=application.reference_number)

    return render(
        request,
        'portal/admin/application_manage.html',
        {
            'application': application,
            'manage_form': manage_form,
            'assign_form': assign_form,
            'status_form': status_form,
            'suggested_department': suggested_department,
            'history_entries': application.status_history.select_related('updated_by', 'department_at_time'),
            'attachments': application.attachments.select_related('uploaded_by'),
            'assignments': application.assignments.select_related('department', 'assigned_by', 'assigned_staff'),
            'timeline_steps': application.get_timeline_steps(),
        },
    )


@login_required
def admin_departments_view(request):
    _require_admin(request.user)
    instance = _resolve_admin_instance(Department, request.GET.get('edit'))

    if request.method == 'POST':
        instance = _resolve_admin_instance(Department, request.POST.get('instance_id'), strict=True)
        form = DepartmentForm(request.POST, instance=instance)
        if form.is_valid():
            dept = form.save()
            messages.success(request, f'Department "{dept.name}" saved successfully.')
            return redirect('portal:admin_departments')
    else:
        form = DepartmentForm(instance=instance)

    departments = Department.objects.annotate(
        assigned_count=Count('assigned_applications', distinct=True),
        staff_count=Count('primary_users', distinct=True, filter=Q(primary_users__role=User.Role.STAFF)),
    ).order_by('department_type', 'name')

    return render(
        request,
        'portal/admin/departments.html',
        {'departments': departments, 'form': form, 'editing': instance},
    )


@login_required
def admin_categories_view(request):
    _require_admin(request.user)
    instance = _resolve_admin_instance(ServiceCategory, request.GET.get('edit'))

    if request.method == 'POST':
        instance = _resolve_admin_instance(ServiceCategory, request.POST.get('instance_id'), strict=True)
        form = ServiceCategoryForm(request.POST, instance=instance)
        if form.is_valid():
            cat = form.save()
            messages.success(request, f'Service category "{cat.name}" saved.')
            return redirect('portal:admin_categories')
    else:
        form = ServiceCategoryForm(instance=instance)

    categories = ServiceCategory.objects.select_related('suggested_department').annotate(
        application_count=Count('applications')
    ).order_by('category_type', 'display_order', 'name')

    return render(
        request,
        'portal/admin/categories.html',
        {'categories': categories, 'form': form, 'editing': instance},
    )


@login_required
def admin_staff_view(request):
    _require_admin(request.user)
    instance = _resolve_admin_instance(User, request.GET.get('edit'), role=User.Role.STAFF)

    if request.method == 'POST':
        instance = _resolve_admin_instance(
            User, request.POST.get('instance_id'), strict=True, role=User.Role.STAFF
        )
        form = StaffAccountForm(request.POST, instance=instance)
        if form.is_valid():
            staff_user = form.save()
            messages.success(request, f'Staff account "{staff_user.get_display_name()}" saved.')
            return redirect('portal:admin_staff')
    else:
        form = StaffAccountForm(instance=instance)

    staff_users = User.objects.filter(role=User.Role.STAFF).select_related('department').prefetch_related(
        'authorized_departments'
    ).order_by('department__name', 'full_name')

    return render(
        request,
        'portal/admin/staff_list.html',
        {'staff_users': staff_users, 'form': form, 'editing': instance},
    )


@login_required
def admin_faqs_view(request):
    _require_admin(request.user)
    instance = _resolve_admin_instance(UniversityFAQ, request.GET.get('edit'))

    if request.method == 'POST':
        instance = _resolve_admin_instance(UniversityFAQ, request.POST.get('instance_id'), strict=True)
        form = UniversityFAQForm(request.POST, instance=instance)
        if form.is_valid():
            faq = form.save()
            messages.success(request, f'FAQ "{faq.question[:50]}" saved.')
            return redirect('portal:admin_faqs')
    else:
        form = UniversityFAQForm(instance=instance)

    faqs = UniversityFAQ.objects.select_related('related_department').order_by('-updated_at')
    return render(
        request,
        'portal/admin/faqs.html',
        {'faqs': faqs, 'form': form, 'editing': instance},
    )


@login_required
@require_POST
def admin_faq_delete_view(request, faq_id: int):
    _require_admin(request.user)
    faq = get_object_or_404(UniversityFAQ, id=faq_id)
    faq.delete()
    messages.info(request, 'FAQ entry removed.')
    return redirect('portal:admin_faqs')


@login_required
@require_POST
def admin_load_demo_cases_view(request):
    _require_admin(request.user)
    from portal.management.commands.seed_unidesk import create_sample_demo_cases

    count = create_sample_demo_cases()
    if count:
        messages.success(request, f'Loaded {count} sample demo cases for preview.')
    else:
        messages.info(request, 'Applications already exist or sample prerequisites are missing.')
    return redirect('portal:admin_dashboard')
