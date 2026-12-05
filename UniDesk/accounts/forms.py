import re
from django import forms
from django.contrib.auth import authenticate
from django.contrib.auth.forms import UserCreationForm

from portal.models import Department
from .models import User


def _generate_unique_username(seed_value: str) -> str:
    base = re.sub(r'[^a-z0-9._-]+', '', seed_value.lower())[:24] or 'student'
    candidate = base
    suffix = 1
    while User.objects.filter(username=candidate).exists():
        candidate = f'{base[:20]}_{suffix}'
        suffix += 1
    return candidate


class UniDeskLoginForm(forms.Form):
    """Allow login using email address, username, or student registration number."""

    identifier = forms.CharField(
        label='Email, Username, or Registration Number',
        widget=forms.TextInput(
            attrs={
                'class': 'form-control form-control-lg',
                'placeholder': 'e.g. student@university.edu or REG-2026-0101',
                'autocomplete': 'username',
            }
        ),
    )
    password = forms.CharField(
        strip=False,
        label='Password',
        widget=forms.PasswordInput(
            attrs={
                'class': 'form-control form-control-lg',
                'placeholder': 'Enter your password',
                'autocomplete': 'current-password',
            }
        ),
    )

    def __init__(self, request=None, *args, **kwargs):
        self.request = request
        self.user_cache = None
        super().__init__(*args, **kwargs)

    def clean(self):
        cleaned = super().clean()
        identifier = (cleaned.get('identifier') or '').strip()
        password = cleaned.get('password')
        if identifier and password:
            matched_user = (
                User.objects.filter(email__iexact=identifier).first()
                or User.objects.filter(username__iexact=identifier).first()
                or User.objects.filter(registration_number__iexact=identifier).first()
            )
            username_to_auth = matched_user.username if matched_user else identifier
            self.user_cache = authenticate(
                self.request, username=username_to_auth, password=password
            )
            if self.user_cache is None:
                raise forms.ValidationError(
                    'Invalid credentials. Please check your email/registration number and password.'
                )
            if not self.user_cache.is_active:
                raise forms.ValidationError('This account is inactive. Contact university administration.')
        return cleaned

    def get_user(self):
        return self.user_cache


class StudentRegistrationForm(UserCreationForm):
    """Self-service registration form strictly creating Student accounts."""

    full_name = forms.CharField(
        max_length=150,
        label='Full Name',
        widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Ayesha Siddiqui'}),
    )
    email = forms.EmailField(
        label='University Email',
        widget=forms.EmailInput(attrs={'class': 'form-control', 'placeholder': 'ayesha@university.edu'}),
    )
    registration_number = forms.CharField(
        max_length=40,
        label='Registration Number',
        widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'REG-2026-0105'}),
    )
    department = forms.ModelChoiceField(
        queryset=Department.objects.filter(is_active=True),
        label='Academic Department',
        empty_label='Select your department',
        widget=forms.Select(attrs={'class': 'form-select'}),
    )
    degree_program = forms.CharField(
        max_length=120,
        label='Degree Program',
        widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'BS Computer Science'}),
    )
    semester = forms.CharField(
        max_length=40,
        required=False,
        label='Current Semester',
        widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': '6th Semester'}),
    )
    phone_number = forms.CharField(
        max_length=30,
        required=False,
        label='Phone Number',
        widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': '+92 300 1234567'}),
    )

    class Meta:
        model = User
        fields = (
            'full_name',
            'email',
            'registration_number',
            'department',
            'degree_program',
            'semester',
            'phone_number',
            'password1',
            'password2',
        )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        academic_depts = Department.objects.filter(
            is_active=True, department_type=Department.DepartmentType.ACADEMIC
        )
        if academic_depts.exists():
            self.fields['department'].queryset = academic_depts
        self.fields['password1'].widget.attrs.update({'class': 'form-control', 'placeholder': 'Create a strong password'})
        self.fields['password2'].widget.attrs.update({'class': 'form-control', 'placeholder': 'Confirm password'})

    def clean_email(self):
        email = self.cleaned_data['email'].strip().lower()
        if User.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError('An account with this email already exists.')
        return email

    def clean_registration_number(self):
        reg = self.cleaned_data['registration_number'].strip().upper()
        if User.objects.filter(registration_number__iexact=reg).exists():
            raise forms.ValidationError('This registration number is already registered.')
        return reg

    def save(self, commit=True):
        user = super().save(commit=False)
        user.role = User.Role.STUDENT
        user.username = _generate_unique_username(
            self.cleaned_data['registration_number'] or self.cleaned_data['email'].split('@')[0]
        )
        user.email = self.cleaned_data['email']
        user.registration_number = self.cleaned_data['registration_number']
        if commit:
            user.save()
        return user


class ProfileUpdateForm(forms.ModelForm):
    """Profile editing form without allowing role or privilege changes."""

    class Meta:
        model = User
        fields = ('full_name', 'phone_number', 'degree_program', 'semester')
        widgets = {
            'full_name': forms.TextInput(attrs={'class': 'form-control'}),
            'phone_number': forms.TextInput(attrs={'class': 'form-control'}),
            'degree_program': forms.TextInput(attrs={'class': 'form-control'}),
            'semester': forms.TextInput(attrs={'class': 'form-control'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance and self.instance.pk and not self.instance.is_student:
            self.fields.pop('degree_program', None)
            self.fields.pop('semester', None)
