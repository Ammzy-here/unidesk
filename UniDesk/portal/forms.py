from django import forms
from django.utils.text import slugify

from accounts.models import User
from .models import Application, Department, ServiceCategory, UniversityFAQ


class MultipleFileInput(forms.ClearableFileInput):
    allow_multiple_selected = True


class MultipleFileField(forms.FileField):
    """Django 5/6 compatible multi-file upload field."""

    def __init__(self, *args, **kwargs):
        kwargs.setdefault(
            'widget',
            MultipleFileInput(
                attrs={
                    'class': 'form-control',
                    'accept': '.pdf,.jpg,.jpeg,.png',
                    'multiple': True,
                }
            ),
        )
        super().__init__(*args, **kwargs)

    def clean(self, data, initial=None):
        single_file_clean = super().clean
        if isinstance(data, (list, tuple)):
            return [single_file_clean(d, initial) for d in data if d]
        return [single_file_clean(data, initial)] if data else []


class ApplicationSubmitForm(forms.ModelForm):
    """Dynamic student application or complaint submission form."""

    attachments = MultipleFileField(
        required=False,
        help_text='Accepted formats: PDF, JPG, JPEG, PNG (max 5 MB per file, up to 5 files).',
    )

    class Meta:
        model = Application
        fields = (
            'service_category',
            'student_name',
            'registration_number',
            'student_department',
            'degree_program',
            'semester',
            'contact_email',
            'phone_number',
            'related_department',
            'subject',
            'description',
        )
        widgets = {
            'service_category': forms.Select(attrs={'class': 'form-select', 'id': 'id_service_category'}),
            'student_name': forms.TextInput(attrs={'class': 'form-control'}),
            'registration_number': forms.TextInput(attrs={'class': 'form-control'}),
            'student_department': forms.Select(attrs={'class': 'form-select'}),
            'degree_program': forms.TextInput(attrs={'class': 'form-control'}),
            'semester': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g., 6th Semester'}),
            'contact_email': forms.EmailInput(attrs={'class': 'form-control'}),
            'phone_number': forms.TextInput(attrs={'class': 'form-control', 'placeholder': '+92 300 0000000'}),
            'related_department': forms.Select(attrs={'class': 'form-select'}),
            'subject': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Concise summary of your request or complaint'}),
            'description': forms.Textarea(attrs={'class': 'form-control', 'rows': 4, 'placeholder': 'Provide complete details so the assigned department can process your request without delays...'}),
        }

    def __init__(self, *args, mode: str = 'service', user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.mode = mode
        if mode == 'complaint':
            self.fields['service_category'].queryset = ServiceCategory.objects.filter(
                is_active=True, request_kind=ServiceCategory.RequestKind.COMPLAINT
            )
            self.fields['service_category'].label = 'Complaint Category'
            self.fields['subject'].label = 'Complaint Subject'
            self.fields['related_department'].label = 'Related Department / Office (Optional)'
        else:
            self.fields['service_category'].queryset = ServiceCategory.objects.filter(is_active=True)
            self.fields['service_category'].label = 'Service / Application Category'
            self.fields['subject'].label = 'Application Subject'
            self.fields['related_department'].label = 'Related Department (Optional)'

        self.fields['service_category'].empty_label = 'Select a category...'
        academic_depts = Department.objects.filter(
            is_active=True, department_type=Department.DepartmentType.ACADEMIC
        )
        self.fields['student_department'].queryset = (
            academic_depts if academic_depts.exists() else Department.objects.filter(is_active=True)
        )
        self.fields['student_department'].empty_label = 'Select your department'
        self.fields['related_department'].queryset = Department.objects.filter(is_active=True)
        self.fields['related_department'].empty_label = 'Let administration route automatically (or choose)'
        self.fields['related_department'].required = False

        if user and user.is_authenticated and not self.is_bound:
            self.initial.setdefault('student_name', user.get_display_name())
            self.initial.setdefault('registration_number', user.registration_number or '')
            self.initial.setdefault('student_department', user.department_id)
            self.initial.setdefault('degree_program', user.degree_program)
            self.initial.setdefault('semester', user.semester)
            self.initial.setdefault('contact_email', user.email)
            self.initial.setdefault('phone_number', user.phone_number)


class StudentAdditionalInfoForm(forms.Form):
    """Allows students to respond to staff requests and upload missing documents."""

    response_message = forms.CharField(
        label='Response / Additional Details',
        widget=forms.Textarea(
            attrs={
                'class': 'form-control',
                'rows': 3,
                'placeholder': 'Provide the requested clarification or explain the uploaded documents...',
            }
        ),
    )
    attachments = MultipleFileField(required=False)


class StaffDepartmentSelect(forms.Select):
    def create_option(self, name, value, *args, **kwargs):
        option = super().create_option(name, value, *args, **kwargs)
        if value:
            staff = value.instance
            department_ids = {dept.pk for dept in staff.authorized_departments.all()}
            if staff.department_id:
                department_ids.add(staff.department_id)
            option['attrs']['data-departments'] = ' '.join(map(str, sorted(department_ids)))
        return option


class DashboardDateForm(forms.Form):
    date_from = forms.DateField(required=False)
    date_to = forms.DateField(required=False)

    def clean(self):
        dates = super().clean()
        if dates.get('date_from') and dates.get('date_to') and dates['date_from'] > dates['date_to']:
            raise forms.ValidationError('Submitted From must be on or before Submitted To.')
        return dates


class DepartmentAssignForm(forms.Form):
    """Used by administrators to assign or transfer applications between departments."""

    department = forms.ModelChoiceField(
        queryset=Department.objects.filter(is_active=True),
        label='Assign / Transfer to Department',
        widget=forms.Select(attrs={'class': 'form-select'}),
    )
    assigned_staff = forms.ModelChoiceField(
        queryset=User.objects.none(),
        required=False,
        label='Specific Staff Member (Optional)',
        empty_label='Any authorized staff in department',
        widget=StaffDepartmentSelect(attrs={'class': 'form-select'}),
    )
    new_status = forms.ChoiceField(
        choices=[('', 'Keep / Auto-update Status')] + list(Application.Status.choices),
        required=False,
        label='Update Status',
        widget=forms.Select(attrs={'class': 'form-select'}),
    )
    student_comment = forms.CharField(
        required=False,
        label='Student-Visible Update',
        widget=forms.Textarea(
            attrs={'class': 'form-control', 'rows': 2, 'placeholder': 'Optional message visible to the student...'}
        ),
    )
    assignment_note = forms.CharField(
        required=False,
        label='Private Internal Assignment Note (Staff/Admin Only)',
        widget=forms.Textarea(
            attrs={'class': 'form-control', 'rows': 2, 'placeholder': 'Internal instructions for the receiving department...'}
        ),
    )

    def __init__(self, *args, application, **kwargs):
        super().__init__(*args, **kwargs)
        choices = StaffStatusUpdateForm(application=application).fields['new_status'].choices
        self.fields['new_status'].choices = [('', 'Keep / Auto-update Status'), *choices]
        self.fields['assigned_staff'].queryset = User.objects.filter(
            role=User.Role.STAFF, is_active=True
        ).select_related('department').prefetch_related('authorized_departments')

    def clean(self):
        data = super().clean()
        staff = data.get('assigned_staff')
        department = data.get('department')
        if staff and department and not staff.get_authorized_departments().filter(pk=department.pk).exists():
            self.add_error('assigned_staff', 'Choose a staff member authorized for this department.')
        return data


class AdminCaseManageForm(forms.Form):
    """Unified administrator form for assigning departments, staff, status, and notes in one place."""

    department = forms.ModelChoiceField(
        queryset=Department.objects.filter(is_active=True),
        required=False,
        empty_label='— Select Department —',
        label='Assigned Department',
        widget=forms.Select(attrs={'class': 'form-select', 'id': 'id_manage_department'}),
    )
    assigned_staff = forms.ModelChoiceField(
        queryset=User.objects.none(),
        required=False,
        label='Specific Staff Member (Optional)',
        empty_label='Any authorized staff in department',
        widget=StaffDepartmentSelect(attrs={'class': 'form-select', 'id': 'id_manage_staff'}),
    )
    new_status = forms.ChoiceField(
        choices=[('', 'Keep current / Auto-update on assign')] + list(Application.Status.choices),
        required=False,
        label='Case Status',
        widget=forms.Select(attrs={'class': 'form-select', 'id': 'id_manage_status'}),
    )
    student_comment = forms.CharField(
        required=False,
        label='Message to Student (Visible on Student Timeline)',
        widget=forms.Textarea(
            attrs={
                'class': 'form-control',
                'rows': 2,
                'id': 'id_manage_student_comment',
                'placeholder': 'Optional update visible to the student...',
            }
        ),
    )
    internal_note = forms.CharField(
        required=False,
        label='Internal Note (Staff & Admin Only)',
        widget=forms.Textarea(
            attrs={
                'class': 'form-control',
                'rows': 2,
                'id': 'id_manage_internal_note',
                'placeholder': 'Optional private instructions or remarks for staff...',
            }
        ),
    )

    def __init__(self, *args, application: Application, **kwargs):
        super().__init__(*args, **kwargs)
        choices = StaffStatusUpdateForm(application=application).fields['new_status'].choices
        current_label = application.get_current_status_display()
        self.fields['new_status'].choices = [
            ('', f'Keep current ({current_label}) / Auto-update on assign'),
            *choices,
        ]
        self.fields['assigned_staff'].queryset = User.objects.filter(
            role=User.Role.STAFF, is_active=True
        ).select_related('department').prefetch_related('authorized_departments')

    def clean(self):
        data = super().clean()
        staff = data.get('assigned_staff')
        department = data.get('department')
        if staff and not department:
            self.add_error('department', 'Select a department before assigning a specific staff member.')
        elif staff and department and not staff.get_authorized_departments().filter(pk=department.pk).exists():
            self.add_error('assigned_staff', 'Choose a staff member authorized for this department.')
        return data


class RestrictedStatusSelect(forms.Select):
    """Select widget that marks restricted approval options disabled in HTML when disallowed."""

    def __init__(self, *args, disabled_values=None, **kwargs):
        self.disabled_values = set(disabled_values or ())
        super().__init__(*args, **kwargs)

    def create_option(self, name, value, *args, **kwargs):
        option = super().create_option(name, value, *args, **kwargs)
        if str(value) in self.disabled_values:
            option['attrs']['disabled'] = 'disabled'
        return option


class StaffStatusUpdateForm(forms.Form):
    """Used by department staff and admins to update status, forward, or add notes."""

    new_status = forms.ChoiceField(
        choices=Application.Status.choices,
        label='New Status',
        widget=RestrictedStatusSelect(attrs={'class': 'form-select', 'id': 'id_staff_new_status'}),
    )
    target_department = forms.ModelChoiceField(
        queryset=Department.objects.filter(is_active=True),
        required=False,
        empty_label='Keep in current department',
        label='Forward / Return to Department (Optional)',
        widget=forms.Select(attrs={'class': 'form-select', 'id': 'id_target_department'}),
    )
    student_comment = forms.CharField(
        required=False,
        label='Student-Visible Comment',
        widget=forms.Textarea(
            attrs={
                'class': 'form-control',
                'rows': 3,
                'placeholder': 'Update visible to the student on their tracking timeline...',
            }
        ),
    )
    internal_note = forms.CharField(
        required=False,
        label='Private Internal Note (Hidden from Student)',
        widget=forms.Textarea(
            attrs={
                'class': 'form-control',
                'rows': 2,
                'placeholder': 'Internal verification details, record checks, or staff-only remarks...',
            }
        ),
    )

    def __init__(self, *args, application: Application | None = None, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        if application:
            self.initial.setdefault('new_status', application.current_status)
            if application.is_complaint:
                order = [
                    Application.Status.ASSIGNED,
                    Application.Status.INVESTIGATION_IN_PROGRESS,
                    Application.Status.ADDITIONAL_INFO_REQUIRED,
                    Application.Status.FORWARDED_FOR_APPROVAL,
                    Application.Status.RESOLUTION_PROPOSED,
                    Application.Status.APPROVED,
                    Application.Status.RESOLVED,
                    Application.Status.CLOSED,
                    Application.Status.REJECTED,
                ]
            else:
                order = [
                    Application.Status.RECEIVED,
                    Application.Status.UNDER_REVIEW,
                    Application.Status.ADDITIONAL_INFO_REQUIRED,
                    Application.Status.FORWARDED_FOR_APPROVAL,
                    Application.Status.APPROVED,
                    Application.Status.PROCESSING,
                    Application.Status.READY_FOR_COLLECTION,
                    Application.Status.COMPLETED,
                    Application.Status.REJECTED,
                ]

            if all(s.value != application.current_status for s in order):
                order = [Application.Status(application.current_status), *order]

            can_decide = True
            if user is not None and not user.is_admin_user:
                can_decide = bool(
                    getattr(user, 'can_approve_requests', False)
                    and application.forwarded_by_id != user.id
                )

            disabled_values = set()
            if not can_decide:
                for restricted in (Application.Status.APPROVED, Application.Status.REJECTED):
                    if restricted.value != application.current_status:
                        disabled_values.add(restricted.value)

            self.fields['new_status'].widget.disabled_values = disabled_values
            self.fields['new_status'].choices = [
                (
                    s.value,
                    f'{s.label} (Approver Only)' if s.value in disabled_values else s.label,
                )
                for s in order
            ]


class DepartmentForm(forms.ModelForm):
    class Meta:
        model = Department
        fields = ('name', 'code', 'department_type', 'description', 'contact_email', 'is_active')
        widgets = {
            'name': forms.TextInput(attrs={'class': 'form-control'}),
            'code': forms.TextInput(attrs={'class': 'form-control'}),
            'department_type': forms.Select(attrs={'class': 'form-select'}),
            'description': forms.Textarea(attrs={'class': 'form-control', 'rows': 2}),
            'contact_email': forms.EmailInput(attrs={'class': 'form-control'}),
            'is_active': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
        }


class ServiceCategoryForm(forms.ModelForm):
    class Meta:
        model = ServiceCategory
        fields = (
            'name',
            'category_type',
            'request_kind',
            'suggested_department',
            'form_template_key',
            'required_documents_hint',
            'description',
            'icon_name',
            'display_order',
            'is_active',
        )
        widgets = {
            'name': forms.TextInput(attrs={'class': 'form-control'}),
            'category_type': forms.Select(attrs={'class': 'form-select'}),
            'request_kind': forms.Select(attrs={'class': 'form-select'}),
            'suggested_department': forms.Select(attrs={'class': 'form-select'}),
            'form_template_key': forms.Select(
                choices=[
                    ('transcript', 'Transcript Request Fields'),
                    ('degree', 'Degree / Certificate Fields'),
                    ('academic_issue', 'Academic Issue Fields'),
                    ('financial', 'Financial / Fee Fields'),
                    ('complaint', 'Complaint Incident Fields'),
                    ('personal_info', 'Personal Info Correction Fields'),
                    ('general', 'General Request Fields'),
                ],
                attrs={'class': 'form-select'},
            ),
            'required_documents_hint': forms.TextInput(attrs={'class': 'form-control'}),
            'description': forms.Textarea(attrs={'class': 'form-control', 'rows': 2}),
            'icon_name': forms.TextInput(attrs={'class': 'form-control'}),
            'display_order': forms.NumberInput(attrs={'class': 'form-control'}),
            'is_active': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
        }

    def save(self, commit=True):
        instance = super().save(commit=False)
        if not instance.slug:
            base = slugify(instance.name)[:130] or 'service'
            candidate = base
            idx = 1
            while ServiceCategory.objects.filter(slug=candidate).exclude(pk=instance.pk).exists():
                candidate = f'{base}-{idx}'
                idx += 1
            instance.slug = candidate
        if commit:
            instance.save()
        return instance


class UniversityFAQForm(forms.ModelForm):
    class Meta:
        model = UniversityFAQ
        fields = ('question', 'answer', 'related_department', 'is_demo_data', 'is_active')
        widgets = {
            'question': forms.TextInput(attrs={'class': 'form-control'}),
            'answer': forms.Textarea(attrs={'class': 'form-control', 'rows': 3}),
            'related_department': forms.Select(attrs={'class': 'form-select'}),
            'is_demo_data': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
            'is_active': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
        }


class StaffAccountForm(forms.ModelForm):
    """Admin form to create or update Department Staff accounts and permissions."""

    password = forms.CharField(
        required=False,
        strip=False,
        widget=forms.PasswordInput(attrs={'class': 'form-control', 'placeholder': 'Set initial / new password'}),
        help_text='Required when creating a new staff account. Leave blank when editing to keep existing password.',
    )

    class Meta:
        model = User
        fields = (
            'username',
            'full_name',
            'email',
            'department',
            'authorized_departments',
            'phone_number',
            'can_approve_requests',
            'is_active',
        )
        widgets = {
            'username': forms.TextInput(attrs={'class': 'form-control'}),
            'full_name': forms.TextInput(attrs={'class': 'form-control'}),
            'email': forms.EmailInput(attrs={'class': 'form-control'}),
            'department': forms.Select(attrs={'class': 'form-select'}),
            'authorized_departments': forms.SelectMultiple(attrs={'class': 'form-select', 'size': 4}),
            'phone_number': forms.TextInput(attrs={'class': 'form-control'}),
            'can_approve_requests': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
            'is_active': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['department'].queryset = Department.objects.filter(is_active=True)
        self.fields['department'].required = True
        self.fields['department'].empty_label = 'Select primary department'
        self.fields['authorized_departments'].queryset = Department.objects.filter(is_active=True)

    def clean_email(self):
        email = self.cleaned_data['email'].strip().lower()
        qs = User.objects.filter(email__iexact=email)
        if self.instance.pk:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise forms.ValidationError('An account with this email already exists.')
        return email

    def clean(self):
        cleaned = super().clean()
        if not self.instance.pk and not cleaned.get('password'):
            self.add_error('password', 'Password is required when creating a new staff account.')
        return cleaned

    def save(self, commit=True):
        user = super().save(commit=False)
        user.role = User.Role.STAFF
        pw = self.cleaned_data.get('password')
        if pw:
            user.set_password(pw)
        if commit:
            user.save()
            self.save_m2m()
        return user
