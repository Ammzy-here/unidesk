from django.contrib import messages
from django.contrib.auth import login, logout
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from .forms import ProfileUpdateForm, StudentRegistrationForm, UniDeskLoginForm


def _redirect_for_user(user):
    if user.is_admin_user:
        return redirect('portal:admin_dashboard')
    if user.is_staff_member:
        return redirect('portal:staff_dashboard')
    return redirect('portal:student_dashboard')


def login_view(request):
    if request.user.is_authenticated:
        return _redirect_for_user(request.user)

    next_url = request.GET.get('next') or request.POST.get('next') or ''
    if request.method == 'POST':
        form = UniDeskLoginForm(request, data=request.POST)
        if form.is_valid():
            user = form.get_user()
            login(request, user)
            messages.success(request, f'Welcome back, {user.get_display_name()}.')
            if next_url and url_has_allowed_host_and_scheme(next_url, allowed_hosts={request.get_host()}):
                return redirect(next_url)
            return _redirect_for_user(user)
    else:
        form = UniDeskLoginForm(request)

    return render(request, 'accounts/login.html', {'form': form, 'next': next_url})


def register_view(request):
    if request.user.is_authenticated:
        return _redirect_for_user(request.user)

    if request.method == 'POST':
        form = StudentRegistrationForm(request.POST)
        if form.is_valid():
            user = form.save()
            login(request, user)
            messages.success(
                request,
                f'Account created for {user.get_display_name()} ({user.registration_number}). Welcome to UniDesk!',
            )
            return redirect('portal:student_dashboard')
    else:
        form = StudentRegistrationForm()

    return render(request, 'accounts/register.html', {'form': form})


@require_POST
def logout_view(request):
    logout(request)
    messages.info(request, 'You have been signed out safely.')
    return redirect('portal:landing')


@login_required
def profile_view(request):
    if request.method == 'POST':
        form = ProfileUpdateForm(request.POST, instance=request.user)
        if form.is_valid():
            form.save()
            messages.success(request, 'Your profile details have been updated.')
            return redirect('accounts:profile')
    else:
        form = ProfileUpdateForm(instance=request.user)

    return render(request, 'accounts/profile.html', {'form': form})
