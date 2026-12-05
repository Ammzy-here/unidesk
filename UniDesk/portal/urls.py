from django.urls import path

from . import admin_views, staff_views, views

app_name = 'portal'

urlpatterns = [
    # Public & Shared Navigation
    path('', views.landing_view, name='landing'),
    path('dashboard/', views.dashboard_redirect_view, name='dashboard_redirect'),
    path('services/', views.services_catalog_view, name='services'),

    # Student Workspace
    path('student/dashboard/', views.student_dashboard_view, name='student_dashboard'),
    path('applications/submit/', views.submit_application_view, name='submit_application'),
    path('complaints/submit/', views.submit_complaint_view, name='submit_complaint'),
    path('applications/track/', views.track_applications_view, name='track_applications'),
    path('applications/<str:reference_number>/', views.application_detail_view, name='application_detail'),
    path(
        'applications/<str:reference_number>/attachments/<int:attachment_id>/download/',
        views.download_attachment_view,
        name='download_attachment',
    ),

    # Department Staff Workspace
    path('staff-portal/', staff_views.staff_dashboard_view, name='staff_dashboard'),
    path(
        'staff-portal/applications/<str:reference_number>/',
        staff_views.staff_application_process_view,
        name='staff_application_process',
    ),

    # University Administrator Workspace
    path('admin-portal/', admin_views.admin_dashboard_view, name='admin_dashboard'),
    path(
        'admin-portal/applications/<str:reference_number>/',
        admin_views.admin_application_manage_view,
        name='admin_application_manage',
    ),
    path('admin-portal/departments/', admin_views.admin_departments_view, name='admin_departments'),
    path('admin-portal/categories/', admin_views.admin_categories_view, name='admin_categories'),
    path('admin-portal/staff/', admin_views.admin_staff_view, name='admin_staff'),
    path('admin-portal/faqs/', admin_views.admin_faqs_view, name='admin_faqs'),
    path('admin-portal/faqs/<int:faq_id>/delete/', admin_views.admin_faq_delete_view, name='admin_faq_delete'),
    path('admin-portal/load-demo-cases/', admin_views.admin_load_demo_cases_view, name='admin_load_demo_cases'),
]
