from io import BytesIO
from tempfile import TemporaryDirectory
from django.test import override_settings
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase
from django.urls import reverse
from PIL import Image

from accounts.models import User
from portal.management.commands.seed_unidesk import (
    DEPARTMENTS_DATA,
    SERVICES_DATA,
)
from portal.models import (
    Application,
    ApplicationAttachment,
    ApplicationStatusHistory,
    Department,
    ServiceCategory,
)


def make_test_png(name='sample_id.png'):
    buf = BytesIO()
    img = Image.new('RGB', (40, 40), color=(15, 37, 87))
    img.save(buf, format='PNG')
    buf.seek(0)
    return SimpleUploadedFile(name, buf.read(), content_type='image/png')


def make_test_pdf(name='supporting_doc.pdf'):
    pdf_bytes = b'%PDF-1.4\n1 0 obj\n<< /Type /Catalog >>\nendobj\ntrailer\n<< /Root 1 0 R >>\n%%EOF\n'
    return SimpleUploadedFile(name, pdf_bytes, content_type='application/pdf')


class UniDeskEndToEndWorkflowTests(TestCase):
    def setUp(self):
        uploads = TemporaryDirectory()
        self.addCleanup(uploads.cleanup)
        self.enterContext(override_settings(MEDIA_ROOT=uploads.name))

    @classmethod
    def setUpTestData(cls):
        cls.dept_map = {}
        for name, code, dtype, desc, email in DEPARTMENTS_DATA:
            cls.dept_map[code] = Department.objects.create(
                name=name, code=code, department_type=dtype, description=desc, contact_email=email
            )
        from django.utils.text import slugify
        for idx, (name, cat_type, req_kind, dept_code, tpl_key, icon, docs_hint, desc) in enumerate(SERVICES_DATA, start=1):
            ServiceCategory.objects.create(
                name=name,
                slug=slugify(name),
                category_type=cat_type,
                request_kind=req_kind,
                suggested_department=cls.dept_map[dept_code],
                form_template_key=tpl_key,
                icon_name=icon,
                required_documents_hint=docs_hint,
                description=desc,
                display_order=idx,
            )

        cls.admin_user = User.objects.create_user(
            username='admin_u',
            email='admin@test.edu',
            password='password123',
            full_name='Admin User',
            role=User.Role.ADMIN,
            department=cls.dept_map['REG'],
            can_approve_requests=True,
        )
        cls.exam_staff = User.objects.create_user(
            username='exam_u',
            email='exam@test.edu',
            password='password123',
            full_name='Exam Officer',
            role=User.Role.STAFF,
            department=cls.dept_map['EXAM'],
            can_approve_requests=False,
        )
        cls.reg_approver = User.objects.create_user(
            username='reg_u',
            email='reg@test.edu',
            password='password123',
            full_name='Registrar Approver',
            role=User.Role.STAFF,
            department=cls.dept_map['REG'],
            can_approve_requests=True,
        )
        cls.finance_staff = User.objects.create_user(
            username='fin_u',
            email='finance@test.edu',
            password='password123',
            full_name='Finance Officer',
            role=User.Role.STAFF,
            department=cls.dept_map['FIN'],
            can_approve_requests=False,
        )
        cls.other_student = User.objects.create_user(
            username='other_student',
            email='other@test.edu',
            password='password123',
            full_name='Other Student',
            role=User.Role.STUDENT,
            registration_number='REG-2026-9999',
            department=cls.dept_map['EE'],
            degree_program='BS Electrical Engineering',
        )

    def test_section17_complete_transcript_workflow_and_privacy(self):
        client = Client()

        # 1. Register a student
        reg_resp = client.post(
            reverse('accounts:register'),
            {
                'full_name': 'Zainab Raza',
                'email': 'zainab@test.edu',
                'registration_number': 'REG-2026-0042',
                'department': self.dept_map['CS'].id,
                'degree_program': 'BS Computer Science',
                'semester': '7th Semester',
                'phone_number': '+92 300 1112233',
                'password1': 'StrongPass!2026',
                'password2': 'StrongPass!2026',
            },
        )
        self.assertEqual(reg_resp.status_code, 302)
        student_user = User.objects.get(email='zainab@test.edu')
        self.assertEqual(student_user.role, User.Role.STUDENT)

        # 2. Student logs in
        client.logout()
        login_resp = client.post(
            reverse('accounts:login'),
            {'identifier': 'zainab@test.edu', 'password': 'StrongPass!2026'},
        )
        self.assertRedirects(login_resp, reverse('portal:student_dashboard'))

        # 3-6. Student selects Official Transcript Request, fills dynamic fields, uploads PDF, submits
        transcript_cat = ServiceCategory.objects.get(name='Official Transcript Request')
        submit_resp = client.post(
            reverse('portal:submit_application'),
            {
                'service_category': transcript_cat.id,
                'student_name': 'Zainab Raza',
                'registration_number': 'REG-2026-0042',
                'student_department': self.dept_map['CS'].id,
                'degree_program': 'BS Computer Science',
                'semester': '7th Semester',
                'contact_email': 'zainab@test.edu',
                'phone_number': '+92 300 1112233',
                'subject': 'Transcript for MSc Application',
                'description': 'Please issue 2 copies of my official transcript.',
                'dyn_enrollment_status': 'Current Student',
                'dyn_transcript_purpose': 'Higher Studies / Admission',
                'dyn_copies_requested': '2 Copies',
                'dyn_sealed_envelope': 'Yes - Sealed Envelope',
                'attachments': make_test_pdf('student_id_scan.pdf'),
            },
        )
        self.assertEqual(submit_resp.status_code, 302)

        # 7. System generates UNI-2026-0001
        app = Application.objects.get(student=student_user)
        self.assertRegex(app.reference_number, r'^UNI-\d{4}-0001$')
        self.assertEqual(app.current_status, Application.Status.SUBMITTED)
        self.assertEqual(app.attachments.count(), 1)

        # 8. Student dashboard displays the new application
        dash_resp = client.get(reverse('portal:student_dashboard'))
        self.assertContains(dash_resp, app.reference_number)

        # Privacy check: Unauthenticated user cannot access tracking detail or download attachment
        anon_client = Client()
        self.assertEqual(
            anon_client.get(reverse('portal:application_detail', args=[app.reference_number])).status_code,
            302,
        )
        attachment = app.attachments.first()
        self.assertEqual(
            anon_client.get(
                reverse('portal:download_attachment', args=[app.reference_number, attachment.id])
            ).status_code,
            302,
        )

        # Privacy check: Another student gets 403 Forbidden
        other_client = Client()
        other_client.force_login(self.other_student)
        self.assertEqual(
            other_client.get(reverse('portal:application_detail', args=[app.reference_number])).status_code,
            403,
        )
        self.assertEqual(
            other_client.get(
                reverse('portal:download_attachment', args=[app.reference_number, attachment.id])
            ).status_code,
            403,
        )

        # 9-10. Administrator logs in & assigns to Examination Department
        admin_client = Client()
        admin_client.force_login(self.admin_user)
        assign_resp = admin_client.post(
            reverse('portal:admin_application_manage', args=[app.reference_number]),
            {
                'action_type': 'assign',
                'department': self.dept_map['EXAM'].id,
                'student_comment': 'Assigned to Examination Department.',
                'assignment_note': 'Internal admin note: check GPA lock.',
            },
        )
        self.assertEqual(assign_resp.status_code, 302)
        app.refresh_from_db()
        self.assertEqual(app.assigned_department, self.dept_map['EXAM'])
        self.assertEqual(app.current_status, Application.Status.RECEIVED)

        # Unauthorized department staff (Finance) gets 403
        fin_client = Client()
        fin_client.force_login(self.finance_staff)
        self.assertEqual(
            fin_client.get(
                reverse('portal:staff_application_process', args=[app.reference_number])
            ).status_code,
            403,
        )

        # 11-14. Examination staff opens request, marks Under Review, then requests additional info
        exam_client = Client()
        exam_client.force_login(self.exam_staff)
        exam_client.post(
            reverse('portal:staff_application_process', args=[app.reference_number]),
            {
                'action_type': 'status_update',
                'new_status': Application.Status.UNDER_REVIEW,
                'student_comment': 'Reviewing semester grade sheet.',
                'internal_note': 'Secret internal note: verify CS-301 grade.',
            },
        )
        exam_client.post(
            reverse('portal:staff_application_process', args=[app.reference_number]),
            {
                'action_type': 'status_update',
                'new_status': Application.Status.ADDITIONAL_INFO_REQUIRED,
                'student_comment': 'Please upload your fee clearance receipt.',
                'internal_note': 'Missing fee slip in folder.',
            },
        )

        # 15. Student sees update AND NEVER sees private internal_note
        detail_resp = client.get(reverse('portal:application_detail', args=[app.reference_number]))
        self.assertContains(detail_resp, 'Please upload your fee clearance receipt.')
        self.assertNotContains(detail_resp, 'Secret internal note')
        self.assertNotContains(detail_resp, 'Missing fee slip in folder.')

        # 16. Student uploads missing document
        client.post(
            reverse('portal:application_detail', args=[app.reference_number]),
            {
                'response_message': 'Attached my fee clearance receipt.',
                'attachments': make_test_png('fee_clearance.png'),
            },
        )
        app.refresh_from_db()
        self.assertEqual(app.attachments.count(), 2)
        self.assertEqual(app.current_status, Application.Status.UNDER_REVIEW)

        # 17. Exam staff records review and forwards to Registrar for approval
        exam_client.post(
            reverse('portal:staff_application_process', args=[app.reference_number]),
            {
                'action_type': 'status_update',
                'new_status': Application.Status.FORWARDED_FOR_APPROVAL,
                'target_department': self.dept_map['REG'].id,
                'student_comment': 'Forwarded to Registrar for final sign-off.',
                'internal_note': 'All credits verified.',
            },
        )
        app.refresh_from_db()
        self.assertEqual(app.current_status, Application.Status.FORWARDED_FOR_APPROVAL)
        self.assertEqual(app.assigned_department, self.dept_map['REG'])

        # Anti-self-approval check: even if exam_staff had approval flag, cannot self-approve own forward;
        # regular staff without can_approve_requests also blocked
        self.exam_staff.can_approve_requests = True
        self.exam_staff.authorized_departments.add(self.dept_map['REG'])
        self.exam_staff.save()
        blocked_resp = exam_client.post(
            reverse('portal:staff_application_process', args=[app.reference_number]),
            {
                'action_type': 'status_update',
                'new_status': Application.Status.APPROVED,
                'student_comment': 'Self approving.',
            },
        )
        self.assertContains(blocked_resp, 'cannot approve')
        app.refresh_from_db()
        self.assertEqual(app.current_status, Application.Status.FORWARDED_FOR_APPROVAL)

        # 18. Authorized reviewer (Registrar) approves and returns to Examination Dept
        reg_client = Client()
        reg_client.force_login(self.reg_approver)
        reg_client.post(
            reverse('portal:staff_application_process', args=[app.reference_number]),
            {
                'action_type': 'status_update',
                'new_status': Application.Status.APPROVED,
                'target_department': self.dept_map['EXAM'].id,
                'student_comment': 'Approved by Registrar; returned to Examination Department for printing.',
            },
        )
        app.refresh_from_db()
        self.assertEqual(app.current_status, Application.Status.APPROVED)
        self.assertEqual(app.assigned_department, self.dept_map['EXAM'])

        # 19-20. Exam staff moves to Processing -> Ready for Collection -> Completed
        for st, msg in [
            (Application.Status.PROCESSING, 'Printing sealed transcript.'),
            (Application.Status.READY_FOR_COLLECTION, 'Transcript is ready at Exam Window.'),
            (Application.Status.COMPLETED, 'Transcript collected by student.'),
        ]:
            exam_client.post(
                reverse('portal:staff_application_process', args=[app.reference_number]),
                {
                    'action_type': 'status_update',
                    'new_status': st,
                    'student_comment': msg,
                },
            )

        app.refresh_from_db()
        self.assertEqual(app.current_status, Application.Status.COMPLETED)
        self.assertIsNotNone(app.completed_at)

        # 21. Student sees final status & complete timeline
        final_resp = client.get(reverse('portal:application_detail', args=[app.reference_number]))
        self.assertContains(final_resp, 'Transcript is ready at Exam Window.')
        self.assertContains(final_resp, 'Completed')

    def test_complaint_workflow_and_invalid_upload_rejection(self):
        client = Client()
        client.force_login(self.other_student)

        fee_complaint = ServiceCategory.objects.get(name='Fee Payment Complaint')
        # Reject invalid .exe upload
        bad_file = SimpleUploadedFile('malware.exe', b'MZ...', content_type='application/octet-stream')
        bad_resp = client.post(
            reverse('portal:submit_complaint'),
            {
                'service_category': fee_complaint.id,
                'student_name': 'Other Student',
                'registration_number': 'REG-2026-9999',
                'student_department': self.dept_map['EE'].id,
                'degree_program': 'BS Electrical Engineering',
                'semester': '4th Semester',
                'contact_email': 'other@test.edu',
                'subject': 'Paid challan not showing',
                'description': 'Paid at bank counter yesterday.',
                'dyn_voucher_reference': 'CHL-9001',
                'attachments': bad_file,
            },
        )
        self.assertEqual(bad_resp.status_code, 200)
        self.assertContains(bad_resp, 'unsupported file type')
        self.assertEqual(Application.objects.count(), 0)

        # Valid complaint submission
        ok_resp = client.post(
            reverse('portal:submit_complaint'),
            {
                'service_category': fee_complaint.id,
                'student_name': 'Other Student',
                'registration_number': 'REG-2026-9999',
                'student_department': self.dept_map['EE'].id,
                'degree_program': 'BS Electrical Engineering',
                'semester': '4th Semester',
                'contact_email': 'other@test.edu',
                'related_department': self.dept_map['FIN'].id,
                'subject': 'Paid challan not showing',
                'description': 'Paid at bank counter yesterday.',
                'dyn_voucher_reference': 'CHL-9001',
                'attachments': make_test_png('receipt.png'),
            },
        )
        self.assertEqual(ok_resp.status_code, 302)
        comp = Application.objects.first()
        self.assertTrue(comp.is_complaint)

        # Admin assigns to Finance -> Finance resolves -> Admin closes
        admin_client = Client()
        admin_client.force_login(self.admin_user)
        admin_client.post(
            reverse('portal:admin_application_manage', args=[comp.reference_number]),
            {'action_type': 'assign', 'department': self.dept_map['FIN'].id},
        )
        comp.refresh_from_db()
        self.assertEqual(comp.current_status, Application.Status.ASSIGNED)

        fin_client = Client()
        fin_client.force_login(self.finance_staff)
        fin_client.post(
            reverse('portal:staff_application_process', args=[comp.reference_number]),
            {
                'action_type': 'status_update',
                'new_status': Application.Status.RESOLVED,
                'student_comment': 'Bank payment reconciled and posted to your ledger.',
            },
        )
        admin_client.post(
            reverse('portal:admin_application_manage', args=[comp.reference_number]),
            {
                'action_type': 'status_update',
                'new_status': Application.Status.CLOSED,
                'student_comment': 'Case verified and closed.',
            },
        )
        comp.refresh_from_db()
        self.assertEqual(comp.current_status, Application.Status.CLOSED)

    def test_all_pages_render_without_queue_terms_or_key_leaks(self):
        pages_for_anon = [
            reverse('portal:landing'),
            reverse('portal:services'),
            reverse('accounts:login'),
            reverse('accounts:register'),
            reverse('assistant:chat'),
        ]
        for url in pages_for_anon:
            resp = self.client.get(url)
            self.assertEqual(resp.status_code, 200, f'Failed anon GET {url}')
            body = resp.content.decode('utf-8').lower()
            self.assertNotIn('call next', body)
            self.assertNotIn('queue token', body)
            self.assertNotIn('gemini_api_key', body)

        student_client = Client()
        student_client.force_login(self.other_student)
        for url in [
            reverse('portal:student_dashboard'),
            reverse('portal:submit_application'),
            reverse('portal:submit_complaint'),
            reverse('portal:track_applications'),
            reverse('accounts:profile'),
        ]:
            resp = student_client.get(url)
            self.assertEqual(resp.status_code, 200, f'Failed student GET {url}')

        # Student must not access admin or staff portals
        self.assertEqual(student_client.get(reverse('portal:admin_dashboard')).status_code, 403)
        self.assertEqual(student_client.get(reverse('portal:staff_dashboard')).status_code, 403)

        admin_client = Client()
        admin_client.force_login(self.admin_user)
        for url in [
            reverse('portal:admin_dashboard'),
            reverse('portal:admin_departments'),
            reverse('portal:admin_categories'),
            reverse('portal:admin_staff'),
            reverse('portal:admin_faqs'),
        ]:
            resp = admin_client.get(url)
            self.assertEqual(resp.status_code, 200, f'Failed admin GET {url}')

        staff_client = Client()
        staff_client.force_login(self.exam_staff)
        self.assertEqual(staff_client.get(reverse('portal:staff_dashboard')).status_code, 200)
        self.assertEqual(staff_client.get(reverse('portal:admin_dashboard')).status_code, 403)

    def test_landing_hero_card_hides_steps_when_logged_out_and_shows_when_logged_in(self):
        anon_resp = self.client.get(reverse('portal:landing'))
        self.assertEqual(anon_resp.status_code, 200)
        self.assertContains(anon_resp, 'Available University Services')
        self.assertNotContains(anon_resp, 'Sample Progress Tracking')
        self.assertNotContains(anon_resp, 'Forwarded Internally for Approval')
        self.assertNotContains(anon_resp, 'UniDesk &ndash; One Portal, Every University Service')
        self.assertNotContains(anon_resp, 'UniDesk AI')
        self.assertContains(anon_resp, 'ud-gemini-grad')
        self.assertContains(anon_resp, '>Gemini<')

        student_client = Client()
        student_client.force_login(self.other_student)
        auth_resp = student_client.get(reverse('portal:landing'))
        self.assertEqual(auth_resp.status_code, 200)
        self.assertContains(auth_resp, 'Sample Progress Tracking')
        self.assertContains(auth_resp, 'Forwarded Internally for Approval')

    def make_assigned_case(self, status=Application.Status.RECEIVED):
        return Application.objects.create(
            student=self.other_student,
            service_category=ServiceCategory.objects.get(name='Official Transcript Request'),
            assigned_department=self.dept_map['EXAM'],
            current_status=status,
            subject='Transcript',
        )

    def test_transfer_uses_same_approval_rules_as_status_update(self):
        app = self.make_assigned_case()
        self.client.force_login(self.exam_staff)
        response = self.client.post(reverse('portal:staff_application_process', args=[app.reference_number]), {
            'action_type': 'transfer_department',
            'department': self.dept_map['REG'].pk,
            'new_status': Application.Status.APPROVED,
        })
        self.assertContains(response, 'designated approvers')
        app.refresh_from_db()
        self.assertEqual(app.assigned_department, self.dept_map['EXAM'])
        self.assertEqual(app.current_status, Application.Status.RECEIVED)
        self.assertFalse(app.assignments.exists())

    def test_receiving_department_must_authorize_assignee(self):
        app = self.make_assigned_case()
        self.client.force_login(self.admin_user)
        url = reverse('portal:admin_application_manage', args=[app.reference_number])
        data = {'action_type': 'assign', 'department': self.dept_map['FIN'].pk,
                'assigned_staff': self.exam_staff.pk}
        self.assertContains(self.client.post(url, data), 'authorized for this department')
        self.assertFalse(app.assignments.exists())
        self.exam_staff.authorized_departments.add(self.dept_map['FIN'])
        self.assertEqual(self.client.post(url, data).status_code, 302)
        self.assertEqual(app.assignments.get().assigned_staff, self.exam_staff)

    def test_invalid_dates_and_reversed_range(self):
        self.client.force_login(self.admin_user)
        url = reverse('portal:admin_dashboard')
        self.assertContains(self.client.get(url, {'date_to': '2026-02-30'}), 'Enter a valid date')
        self.assertContains(self.client.get(url, {'date_from': '2026-02-10', 'date_to': '2026-02-01'}),
                            'must be on or before')

    def test_department_counts_are_independent(self):
        self.make_assigned_case()
        self.make_assigned_case()
        self.finance_staff.department = self.dept_map['EXAM']
        self.finance_staff.save()
        self.client.force_login(self.admin_user)
        response = self.client.get(reverse('portal:admin_departments'))
        dept = next(d for d in response.context['departments'] if d.code == 'EXAM')
        self.assertEqual((dept.assigned_count, dept.staff_count), (2, 2))

    def test_unlisted_dynamic_choice_is_rejected(self):
        from portal.utils import extract_dynamic_details
        details, errors = extract_dynamic_details('transcript', {'dyn_copies_requested': '10 Copies'})
        self.assertNotIn('Number of Copies', details)
        self.assertIn('Choose a listed option for Number of Copies.', errors)

    def test_closed_case_cannot_accept_student_response(self):
        app = self.make_assigned_case(Application.Status.COMPLETED)
        self.client.force_login(self.other_student)
        self.client.post(reverse('portal:application_detail', args=[app.reference_number]),
                         {'response_message': 'Later note'})
        self.assertFalse(app.status_history.exists())

    def test_admin_dashboard_quick_assign_and_unified_manage_form(self):
        fee_cat = ServiceCategory.objects.get(name='Fee Payment Complaint')
        app = Application.objects.create(
            student=self.other_student,
            student_name='Ali Hamza',
            registration_number='REG-2026-0101',
            service_category=fee_cat,
            subject='Fee challan issue',
            description='Challan paid at bank.',
            degree_program='BS Computer Science',
            contact_email='other@test.edu',
            is_complaint=True,
        )
        self.client.force_login(self.admin_user)

        # Dashboard renders student name, quick-assign control, and Manage link
        dash_resp = self.client.get(reverse('portal:admin_dashboard'))
        self.assertEqual(dash_resp.status_code, 200)
        self.assertContains(dash_resp, 'Ali Hamza')
        self.assertContains(dash_resp, app.reference_number)
        self.assertContains(dash_resp, 'Assign Dept')

        # Quick-assign directly from dashboard redirects back cleanly
        quick_resp = self.client.post(
            reverse('portal:admin_application_manage', args=[app.reference_number]),
            {
                'action_type': 'assign',
                'department': self.dept_map['FIN'].pk,
                'next': '/admin-portal/?department=unassigned',
            },
        )
        self.assertRedirects(quick_resp, '/admin-portal/?department=unassigned', fetch_redirect_response=False)
        app.refresh_from_db()
        self.assertEqual(app.assigned_department, self.dept_map['FIN'])
        self.assertEqual(app.current_status, Application.Status.ASSIGNED)

        # Manage page displays single unified manage_case form (not duplicate forms)
        manage_url = reverse('portal:admin_application_manage', args=[app.reference_number])
        manage_get = self.client.get(manage_url)
        self.assertContains(manage_get, 'value="manage_case"')
        self.assertNotContains(manage_get, 'value="status_update"')

        # Unified manage_case updates status without creating duplicate department assignment
        before_assignments = app.assignments.count()
        status_resp = self.client.post(
            manage_url,
            {
                'action_type': 'manage_case',
                'department': self.dept_map['FIN'].pk,
                'new_status': Application.Status.INVESTIGATION_IN_PROGRESS,
                'student_comment': 'Finance team investigating receipt.',
                'internal_note': 'Check bank batch.',
            },
        )
        self.assertEqual(status_resp.status_code, 302)
        app.refresh_from_db()
        self.assertEqual(app.current_status, Application.Status.INVESTIGATION_IN_PROGRESS)
        self.assertEqual(app.assignments.count(), before_assignments)

        # Unified manage_case rejects staff from unauthorized department
        bad_staff_resp = self.client.post(
            manage_url,
            {
                'action_type': 'manage_case',
                'department': self.dept_map['FIN'].pk,
                'assigned_staff': self.exam_staff.pk,
            },
        )
        self.assertContains(bad_staff_resp, 'authorized for this department')

        # Unified manage_case can record note-only without status/department change
        note_resp = self.client.post(
            manage_url,
            {
                'action_type': 'manage_case',
                'department': self.dept_map['FIN'].pk,
                'new_status': '',
                'internal_note': 'Follow-up call scheduled.',
            },
        )
        self.assertEqual(note_resp.status_code, 302)
        self.assertTrue(app.status_history.filter(internal_note='Follow-up call scheduled.').exists())

    def test_staff_account_form_email_uniqueness_and_required_department(self):
        self.client.force_login(self.admin_user)
        url = reverse('portal:admin_staff')
        # Case-insensitive duplicate email should fail form validation, not crash with IntegrityError
        dup_resp = self.client.post(
            url,
            {
                'username': 'exam_dup',
                'full_name': 'Exam Dup',
                'email': 'EXAM@TEST.EDU',
                'department': self.dept_map['EXAM'].pk,
                'password': 'password123',
                'is_active': 'on',
            },
        )
        self.assertEqual(dup_resp.status_code, 200)
        self.assertContains(dup_resp, 'already exists')

        # Missing primary department should fail form validation
        no_dept_resp = self.client.post(
            url,
            {
                'username': 'no_dept_staff',
                'full_name': 'No Dept',
                'email': 'nodept@test.edu',
                'password': 'password123',
                'is_active': 'on',
            },
        )
        self.assertEqual(no_dept_resp.status_code, 200)
        self.assertFalse(User.objects.filter(username='no_dept_staff').exists())

    def test_admin_crud_non_numeric_instance_id_returns_404(self):
        self.client.force_login(self.admin_user)
        for route_name in (
            'portal:admin_departments',
            'portal:admin_categories',
            'portal:admin_staff',
            'portal:admin_faqs',
        ):
            resp = self.client.post(reverse(route_name), {'instance_id': 'not-a-number'})
            self.assertEqual(resp.status_code, 404)

    def test_reassignment_updates_originating_dept_and_clears_forwarded_by_after_approval(self):
        app = self.make_assigned_case()
        self.client.force_login(self.admin_user)
        manage_url = reverse('portal:admin_application_manage', args=[app.reference_number])
        # Admin transfers from EXAM -> FIN
        self.client.post(
            manage_url,
            {'action_type': 'manage_case', 'department': self.dept_map['FIN'].pk},
        )
        app.refresh_from_db()
        self.assertEqual(app.originating_department, self.dept_map['FIN'])

        # FIN forwards to REG for approval
        self.client.force_login(self.finance_staff)
        self.client.post(
            reverse('portal:staff_application_process', args=[app.reference_number]),
            {
                'action_type': 'status_update',
                'new_status': Application.Status.FORWARDED_FOR_APPROVAL,
                'target_department': self.dept_map['REG'].pk,
                'student_comment': 'Forwarded from Finance.',
            },
        )
        app.refresh_from_db()
        self.assertEqual(app.originating_department, self.dept_map['FIN'])
        self.assertEqual(app.forwarded_by, self.finance_staff)

        # REG approves -> forwarded_by is cleared cleanly
        self.client.force_login(self.reg_approver)
        self.client.post(
            reverse('portal:staff_application_process', args=[app.reference_number]),
            {
                'action_type': 'status_update',
                'new_status': Application.Status.APPROVED,
                'target_department': self.dept_map['FIN'].pk,
                'student_comment': 'Approved by Registrar.',
            },
        )
        app.refresh_from_db()
        self.assertIsNone(app.forwarded_by)
        self.assertEqual(app.assigned_department, self.dept_map['FIN'])

    def test_admin_can_clear_assigned_staff_and_complete_stage_updates_timestamp(self):
        app = self.make_assigned_case()
        self.client.force_login(self.admin_user)
        manage_url = reverse('portal:admin_application_manage', args=[app.reference_number])
        self.client.post(
            manage_url,
            {
                'action_type': 'manage_case',
                'department': self.dept_map['EXAM'].pk,
                'assigned_staff': self.exam_staff.pk,
            },
        )
        self.assertEqual(app.assignments.filter(completed_at__isnull=True).first().assigned_staff, self.exam_staff)

        # Clear specific staff back to None ("Any authorized staff")
        self.client.post(
            manage_url,
            {
                'action_type': 'manage_case',
                'department': self.dept_map['EXAM'].pk,
                'assigned_staff': '',
            },
        )
        latest = app.assignments.filter(completed_at__isnull=True).first()
        self.assertIsNotNone(latest)
        self.assertIsNone(latest.assigned_staff)

        # complete_stage updates application.updated_at
        old_updated = app.updated_at
        self.client.force_login(self.exam_staff)
        self.client.post(
            reverse('portal:staff_application_process', args=[app.reference_number]),
            {'action_type': 'complete_stage', 'stage_note': 'Stage done'},
        )
        app.refresh_from_db()
        self.assertGreater(app.updated_at, old_updated)

    def test_forms_filters_and_dashboards_render_without_missing_fields(self):
        from portal.forms import ApplicationSubmitForm, StaffStatusUpdateForm

        app = self.make_assigned_case(status=Application.Status.SUBMITTED)
        staff_form = StaffStatusUpdateForm(application=app, user=self.exam_staff)
        self.assertIn(Application.Status.SUBMITTED, [val for val, _ in staff_form.fields['new_status'].choices])
        self.assertIn('disabled', staff_form.as_p())

        submit_form = ApplicationSubmitForm(mode='service', user=self.other_student)
        dept_types = set(submit_form.fields['student_department'].queryset.values_list('department_type', flat=True))
        self.assertEqual(dept_types, {Department.DepartmentType.ACADEMIC})

        # Staff track page shows student name
        self.client.force_login(self.exam_staff)
        track_resp = self.client.get(reverse('portal:track_applications'))
        self.assertContains(track_resp, app.student_name)
        self.assertContains(track_resp, app.registration_number)

        # Workload bar scales safely past 10 active applications
        for idx in range(11):
            self.make_assigned_case()
        self.client.force_login(self.admin_user)
        admin_resp = self.client.get(reverse('portal:admin_dashboard'))
        self.assertGreaterEqual(admin_resp.context['max_dept_active'], 12)
        self.assertNotContains(admin_resp, 'width: 120%;')

    def test_application_save_update_fields_syncs_completed_at(self):
        app = self.make_assigned_case(status=Application.Status.UNDER_REVIEW)
        self.assertIsNone(app.completed_at)
        app.current_status = Application.Status.COMPLETED
        app.save(update_fields=['current_status'])
        app.refresh_from_db()
        self.assertIsNotNone(app.completed_at)

        app.current_status = Application.Status.UNDER_REVIEW
        app.save(update_fields=['current_status'])
        app.refresh_from_db()
        self.assertIsNone(app.completed_at)
