from django.core.management.base import BaseCommand
from django.utils.text import slugify

from accounts.models import User
from portal.models import (
    Application,
    ApplicationStatusHistory,
    Department,
    DepartmentAssignment,
    ServiceCategory,
    UniversityFAQ,
)


DEPARTMENTS_DATA = [
    ('Examination Department', 'EXAM', 'ADMIN_OFFICE', 'Handles official transcripts, degree issuance, exam issues, marks verification, and result corrections.', 'exams@unidesk.edu'),
    ('Registrar & Academic Approvals Office', 'REG', 'ADMIN_OFFICE', 'Central academic records, bonafide/enrollment certificates, personal info corrections, and formal multi-stage approvals.', 'registrar@unidesk.edu'),
    ('Finance & Accounts Office', 'FIN', 'ADMIN_OFFICE', 'Handles tuition fee vouchers, payment reconciliation, scholarships, and fee refund applications.', 'finance@unidesk.edu'),
    ('Student Affairs & Facilities Office', 'SA', 'ADMIN_OFFICE', 'Manages student grievances, faculty/administrative complaints, classroom facilities, and campus support.', 'affairs@unidesk.edu'),
    ('IT Services & Student Portal Desk', 'IT', 'ADMIN_OFFICE', 'Resolves student portal login errors, LMS access problems, and campus digital service technical issues.', 'ithelp@unidesk.edu'),
    ('Department of Computer Science', 'CS', 'ACADEMIC', 'Academic department for BS/MS Computer Science students.', 'cs@unidesk.edu'),
    ('Department of Electrical Engineering', 'EE', 'ACADEMIC', 'Academic department for Electrical & Electronics Engineering students.', 'ee@unidesk.edu'),
    ('Department of Business Administration', 'BBA', 'ACADEMIC', 'Academic department for BBA & MBA students.', 'bba@unidesk.edu'),
]

SERVICES_DATA = [
    # Academic Documents
    ('Official Transcript Request', 'ACADEMIC_DOCUMENTS', 'SERVICE', 'EXAM', 'transcript', 'file-badge', 'Sample docs: Student ID Card, Fee Clearance Receipt', 'Request an official academic transcript for higher studies, employment, or personal records.'),
    ('Degree Issuance Request', 'ACADEMIC_DOCUMENTS', 'SERVICE', 'EXAM', 'degree', 'graduation-cap', 'Sample docs: Final Transcript Copy, Clearance Form, National ID', 'Apply for formal degree certificate issuance after completing all graduation requirements.'),
    ('Provisional Certificate Request', 'ACADEMIC_DOCUMENTS', 'SERVICE', 'EXAM', 'degree', 'file-check-2', 'Sample docs: Final Result Notification, Student ID Copy', 'Obtain a provisional graduation certificate prior to convocation or formal degree printing.'),
    ('Bonafide Certificate Request', 'ACADEMIC_DOCUMENTS', 'SERVICE', 'REG', 'degree', 'shield-check', 'Sample docs: Active Student ID Card', 'Verify active student status for scholarships, visas, banking, or external institutions.'),
    ('Enrollment Verification', 'ACADEMIC_DOCUMENTS', 'SERVICE', 'REG', 'degree', 'badge-check', 'Sample docs: Student ID Card, Current Semester Registration Slip', 'Request an official letter confirming current semester enrollment and degree standing.'),
    ('Character Certificate Request', 'ACADEMIC_DOCUMENTS', 'SERVICE', 'REG', 'degree', 'award', 'Sample docs: Student ID Card, Clearance Verification', 'Apply for an official university character and conduct certificate.'),

    # Academic Issues
    ('Result Correction', 'ACADEMIC_ISSUES', 'SERVICE', 'EXAM', 'academic_issue', 'file-warning', 'Sample docs: Grade Report Screenshot, Marked Paper / Assessment Proof', 'Report grade or GPA calculation discrepancies in published semester results.'),
    ('Attendance Issue', 'ACADEMIC_ISSUES', 'SERVICE', 'CS', 'academic_issue', 'calendar-x', 'Sample docs: Medical Certificate / Approved Leave Note', 'Request review of attendance record discrepancies or approved leave adjustments.'),
    ('Course Registration Issue', 'ACADEMIC_ISSUES', 'SERVICE', 'REG', 'academic_issue', 'book-open-check', 'Sample docs: Advisor Approval Note, Timetable Screenshot', 'Resolve course add/drop errors, prerequisite overrides, or credit-limit blocks.'),
    ('Examination Issue', 'ACADEMIC_ISSUES', 'COMPLAINT', 'EXAM', 'academic_issue', 'clipboard-list', 'Sample docs: Admit Card / Exam Schedule Screenshot', 'Report exam timetable clashes, missing admit cards, or examination hall concerns.'),
    ('Marks Entry Complaint', 'ACADEMIC_ISSUES', 'COMPLAINT', 'EXAM', 'academic_issue', 'list-checks', 'Sample docs: Graded Assignment / Quiz Evidence', 'File a complaint regarding missing or incorrectly entered sessional or final exam marks.'),
    ('Academic Record Correction', 'ACADEMIC_ISSUES', 'SERVICE', 'REG', 'academic_issue', 'folder-cog', 'Sample docs: Admission Letter / Transcript Evidence', 'Correct errors in course codes, credit hours, or historical academic records.'),

    # Financial Issues
    ('Fee Payment Complaint', 'FINANCIAL_ISSUES', 'COMPLAINT', 'FIN', 'financial', 'credit-card', 'Sample docs: Bank Deposit Receipt / Transaction Screenshot', 'Report fee payments made at the bank or online that are not reflected on your student ledger.'),
    ('Fee Voucher Issue', 'FINANCIAL_ISSUES', 'SERVICE', 'FIN', 'financial', 'receipt', 'Sample docs: Fee Structure Notice / Scholarship Award Letter', 'Request correction or re-issuance of an incorrect, expired, or missing semester fee challan.'),
    ('Scholarship Complaint', 'FINANCIAL_ISSUES', 'COMPLAINT', 'FIN', 'financial', 'sparkles', 'Sample docs: Scholarship Offer Letter, CGPA Statement', 'Raise an issue regarding merit/need scholarship disbursement, renewal, or deduction.'),
    ('Fee Refund Request', 'FINANCIAL_ISSUES', 'SERVICE', 'FIN', 'financial', 'undo-2', 'Sample docs: Paid Challan Copy, Security Clearance / Withdrawal Form', 'Request refund of excess fee payment, dropped course charges, or security deposit.'),

    # General Complaints
    ('Faculty-related Complaint', 'GENERAL_COMPLAINTS', 'COMPLAINT', 'SA', 'complaint', 'users', 'Sample docs: Supporting Correspondence or Evidence (Optional)', 'Submit a formal concern regarding instruction, grading fairness, or faculty conduct.'),
    ('Administrative Complaint', 'GENERAL_COMPLAINTS', 'COMPLAINT', 'SA', 'complaint', 'building-2', 'Sample docs: Relevant Receipts or Written Notice', 'Report service delays or procedural issues involving an administrative office.'),
    ('Classroom or Facility Complaint', 'GENERAL_COMPLAINTS', 'COMPLAINT', 'SA', 'complaint', 'wrench', 'Sample docs: Photo of Facility Issue (JPG/PNG)', 'Report broken projectors, HVAC issues, lab equipment faults, or classroom maintenance needs.'),
    ('Student Portal Technical Issue', 'GENERAL_COMPLAINTS', 'COMPLAINT', 'IT', 'complaint', 'laptop', 'Sample docs: Error Screenshot (PNG/JPG)', 'Report login lockouts, broken portal forms, LMS sync problems, or technical bugs.'),
    ('General University Complaint', 'GENERAL_COMPLAINTS', 'COMPLAINT', 'SA', 'complaint', 'message-square-warning', 'Sample docs: Supporting Evidence (Optional)', 'Submit any general campus safety, cafeteria, transport, or university complaint.'),

    # Other Services
    ('Personal Information Correction', 'OTHER_SERVICES', 'SERVICE', 'REG', 'personal_info', 'user-cog', 'Sample docs: Official National ID / Birth Certificate / Passport', 'Update spelling of name, guardian details, CNIC, or date of birth in official records.'),
    ('Document Verification', 'OTHER_SERVICES', 'SERVICE', 'REG', 'general', 'file-search', 'Sample docs: Copy of Document Requiring Verification', 'Request official university verification of previously issued academic documents.'),
    ('General Request', 'OTHER_SERVICES', 'SERVICE', 'REG', 'general', 'file-plus', 'Sample docs: Supporting Letter or Reference (Optional)', 'Submit a custom university administrative request not listed under standard categories.'),
    ('Other Complaint', 'OTHER_SERVICES', 'COMPLAINT', 'SA', 'complaint', 'alert-triangle', 'Sample docs: Supporting Attachments (Optional)', 'File any other complaint that needs administrative review and departmental routing.'),
]

FAQS_DATA = [
    (
        'How can I request my official university transcript?',
        '[Demo Sample Guidance] Log in to UniDesk, click "Submit New Application" (or visit Services -> Academic Documents), and select "Official Transcript Request". Fill in your enrollment status, transcript purpose, and number of copies, attach supporting scans (PDF/JPG/PNG), and submit. You will immediately receive a unique tracking number (e.g., UNI-2026-0001). Confirm official fee or clearance rules with the Examination Department.',
        'EXAM',
    ),
    (
        'Which documents are typically needed for degree issuance?',
        '[Demo Sample Guidance] Applicants commonly prepare a copy of their final transcript/result sheet, university ID card, national ID, and departmental clearance confirmation. Because degree eligibility and convocation deadlines depend on university regulations, always verify final document requirements with the Examination Department or Registrar Office.',
        'EXAM',
    ),
    (
        'How do I submit a complaint on UniDesk?',
        '[Demo Sample Guidance] Click "Submit a Complaint" from your dashboard or navigation menu, choose the matching complaint category (e.g., Fee Payment Complaint, Examination Issue, Classroom or Facility Complaint), describe the incident clearly, and attach screenshots or receipts if available. Administration will route it internally to the responsible department.',
        'SA',
    ),
    (
        'How can I track my application status and what do statuses mean?',
        '[Demo Sample Guidance] Sign in to your UniDesk student account and open "Track My Application" or click "View Details" on your dashboard. Status progression includes Submitted -> Received -> Under Review -> Forwarded for Approval -> Approved -> Processing -> Ready for Collection -> Completed. If you see "Additional Information Required", open the application page to reply and upload missing files.',
        'REG',
    ),
    (
        'Which department handles examination issues and result corrections?',
        '[Demo Sample Guidance] Examination issues, marks entry complaints, official transcripts, degrees, and result corrections are handled internally by the Examination Department (with Registrar approval when required). You never need to carry paper forms between offices yourself.',
        'EXAM',
    ),
    (
        'Which department handles fee vouchers, payment issues, and scholarships?',
        '[Demo Sample Guidance] Fee voucher issues, unposted bank payments, scholarship disbursement questions, and fee refund requests are handled by the Finance & Accounts Office. Upload your challan or bank transaction receipt when submitting.',
        'FIN',
    ),
    (
        'What happens if a department requests additional documents?',
        '[Demo Sample Guidance] Your application status changes to "Additional Information Required" and a staff comment appears in the "Important Updates" feed on your dashboard. Open your application tracking page, type a response in the "Provide Additional Information" box, attach the missing PDF/JPG/PNG files, and submit.',
        'REG',
    ),
]


def create_sample_demo_cases():
    """Create 3 sample multi-stage applications if none exist yet, returning count created."""
    if Application.objects.exists():
        return 0

    student = User.objects.filter(role=User.Role.STUDENT).first()
    admin_user = User.objects.filter(role=User.Role.ADMIN).first()
    exam_staff = User.objects.filter(username='exam_staff').first()
    fin_staff = User.objects.filter(username='finance_staff').first()

    exam_dept = Department.objects.filter(code='EXAM').first()
    fin_dept = Department.objects.filter(code='FIN').first()
    reg_dept = Department.objects.filter(code='REG').first()

    if not (student and exam_dept and fin_dept and reg_dept):
        return 0

    cat_transcript = ServiceCategory.objects.filter(name='Official Transcript Request').first()
    cat_fee = ServiceCategory.objects.filter(name='Fee Payment Complaint').first()
    cat_bonafide = ServiceCategory.objects.filter(name='Bonafide Certificate Request').first()

    created = 0
    if cat_transcript:
        app1 = Application.objects.create(
            student=student,
            service_category=cat_transcript,
            student_name=student.get_display_name(),
            registration_number=student.registration_number or 'REG-2026-0101',
            student_department=student.department,
            degree_program=student.degree_program or 'BS Computer Science',
            semester=student.semester or '6th Semester',
            contact_email=student.email,
            phone_number=student.phone_number,
            subject='Official Transcript for Graduate Scholarship Application (Demo)',
            description='Sample case: Requesting 2 official sealed transcript copies for international scholarship submission.',
            assigned_department=exam_dept,
            originating_department=exam_dept,
            current_status=Application.Status.UNDER_REVIEW,
            extra_details={
                'Enrollment / Graduation Status': 'Current Student',
                'Purpose of Transcript': 'Scholarship Application',
                'Number of Copies': '2 Copies',
            },
        )
        DepartmentAssignment.objects.create(
            application=app1,
            department=exam_dept,
            assigned_by=admin_user,
            assigned_staff=exam_staff,
            assignment_note='Sample routing to Examination Department.',
        )
        ApplicationStatusHistory.objects.create(
            application=app1,
            previous_status='',
            new_status=Application.Status.SUBMITTED,
            updated_by=student,
            student_comment='Application submitted online.',
        )
        ApplicationStatusHistory.objects.create(
            application=app1,
            previous_status=Application.Status.SUBMITTED,
            new_status=Application.Status.UNDER_REVIEW,
            updated_by=exam_staff or admin_user,
            department_at_time=exam_dept,
            student_comment='Examination Department is verifying semester grade records.',
            internal_note='Internal sample check: Verified Semesters 1-5 GPA.',
        )
        created += 1

    if cat_fee:
        app2 = Application.objects.create(
            student=student,
            service_category=cat_fee,
            student_name=student.get_display_name(),
            registration_number=student.registration_number or 'REG-2026-0101',
            student_department=student.department,
            degree_program=student.degree_program or 'BS Computer Science',
            semester=student.semester or '6th Semester',
            contact_email=student.email,
            phone_number=student.phone_number,
            subject='Fall Semester Fee Challan Not Reflected in Ledger (Demo)',
            description='Sample complaint: Paid semester fee challan #CHL-2026-4410 five days ago, portal still shows unpaid.',
            related_department=fin_dept,
            assigned_department=fin_dept,
            originating_department=fin_dept,
            current_status=Application.Status.INVESTIGATION_IN_PROGRESS,
            is_complaint=True,
            extra_details={
                'Fee Voucher / Challan Number': 'CHL-2026-4410',
                'Amount & Payment Date (Optional)': 'PKR 48,000 paid 2026-11-28',
            },
        )
        DepartmentAssignment.objects.create(
            application=app2,
            department=fin_dept,
            assigned_by=admin_user,
            assigned_staff=fin_staff,
            assignment_note='Check bank reconciliation batch #2026-11B.',
        )
        ApplicationStatusHistory.objects.create(
            application=app2,
            previous_status='',
            new_status=Application.Status.SUBMITTED,
            updated_by=student,
            student_comment='Complaint submitted online.',
        )
        ApplicationStatusHistory.objects.create(
            application=app2,
            previous_status=Application.Status.SUBMITTED,
            new_status=Application.Status.INVESTIGATION_IN_PROGRESS,
            updated_by=fin_staff or admin_user,
            department_at_time=fin_dept,
            student_comment='Finance team is cross-checking bank scroll settlement.',
            internal_note='Internal note: Requested bank batch confirmation.',
        )
        created += 1

    if cat_bonafide:
        app3 = Application.objects.create(
            student=student,
            service_category=cat_bonafide,
            student_name=student.get_display_name(),
            registration_number=student.registration_number or 'REG-2026-0101',
            student_department=student.department,
            degree_program=student.degree_program or 'BS Computer Science',
            semester=student.semester or '6th Semester',
            contact_email=student.email,
            phone_number=student.phone_number,
            subject='Bonafide Student Certificate for Bank Account Opening (Demo)',
            description='Sample case: Need bonafide enrollment letter confirming active BS Computer Science status.',
            assigned_department=reg_dept,
            originating_department=reg_dept,
            current_status=Application.Status.COMPLETED,
            extra_details={
                'Program Completion / Graduation Year': 'Active 6th Semester (Expected 2027)',
                'Document Purpose': 'Student Bank Account Opening',
            },
        )
        ApplicationStatusHistory.objects.create(
            application=app3,
            previous_status='',
            new_status=Application.Status.SUBMITTED,
            updated_by=student,
            student_comment='Application submitted online.',
        )
        ApplicationStatusHistory.objects.create(
            application=app3,
            previous_status=Application.Status.SUBMITTED,
            new_status=Application.Status.COMPLETED,
            updated_by=admin_user,
            department_at_time=reg_dept,
            student_comment='Bonafide certificate issued and collected.',
        )
        created += 1

    return created


class Command(BaseCommand):
    help = 'Seed UniDesk departments, 25 service categories, demo FAQs, and demo accounts.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--demo-apps',
            action='store_true',
            help='Also create 3 sample student applications/complaints.',
        )

    def handle(self, *args, **options):
        dept_map = {}
        for name, code, dept_type, desc, email in DEPARTMENTS_DATA:
            dept, _ = Department.objects.update_or_create(
                code=code,
                defaults={
                    'name': name,
                    'department_type': dept_type,
                    'description': desc,
                    'contact_email': email,
                    'is_active': True,
                },
            )
            dept_map[code] = dept

        for order, (name, cat_type, req_kind, dept_code, tpl_key, icon, docs_hint, desc) in enumerate(SERVICES_DATA, start=1):
            ServiceCategory.objects.update_or_create(
                name=name,
                defaults={
                    'slug': slugify(name),
                    'category_type': cat_type,
                    'request_kind': req_kind,
                    'suggested_department': dept_map.get(dept_code),
                    'form_template_key': tpl_key,
                    'icon_name': icon,
                    'required_documents_hint': docs_hint,
                    'description': desc,
                    'display_order': order,
                    'is_active': True,
                },
            )

        for question, answer, dept_code in FAQS_DATA:
            UniversityFAQ.objects.update_or_create(
                question=question,
                defaults={
                    'answer': answer,
                    'related_department': dept_map.get(dept_code),
                    'is_demo_data': True,
                    'is_active': True,
                },
            )

        # Demo Users (only set default password on initial creation)
        demo_accounts = [
            {
                'username': 'unidesk_admin',
                'email': 'admin@unidesk.edu',
                'full_name': 'Dr. Nadia Farooq (Admin)',
                'role': User.Role.ADMIN,
                'department': dept_map['REG'],
                'can_approve_requests': True,
                'password': 'password123',
            },
            {
                'username': 'exam_staff',
                'email': 'exam.staff@unidesk.edu',
                'full_name': 'Tariq Mahmood (Exam Officer)',
                'role': User.Role.STAFF,
                'department': dept_map['EXAM'],
                'can_approve_requests': False,
                'password': 'password123',
            },
            {
                'username': 'registrar_approver',
                'email': 'registrar.approver@unidesk.edu',
                'full_name': 'Prof. Kamran Qureshi (Approver)',
                'role': User.Role.STAFF,
                'department': dept_map['REG'],
                'can_approve_requests': True,
                'password': 'password123',
            },
            {
                'username': 'finance_staff',
                'email': 'finance.staff@unidesk.edu',
                'full_name': 'Sanaullah Khan (Finance Officer)',
                'role': User.Role.STAFF,
                'department': dept_map['FIN'],
                'can_approve_requests': False,
                'password': 'password123',
            },
            {
                'username': 'affairs_staff',
                'email': 'affairs.staff@unidesk.edu',
                'full_name': 'Hina Javed (Student Affairs)',
                'role': User.Role.STAFF,
                'department': dept_map['SA'],
                'can_approve_requests': False,
                'password': 'password123',
            },
            {
                'username': 'demo_student',
                'email': 'student@unidesk.edu',
                'full_name': 'Ali Hamza',
                'role': User.Role.STUDENT,
                'registration_number': 'REG-2026-0101',
                'department': dept_map['CS'],
                'degree_program': 'BS Computer Science',
                'semester': '6th Semester',
                'phone_number': '+92 300 5550101',
                'can_approve_requests': False,
                'password': 'password123',
            },
        ]

        for acc in demo_accounts:
            pw = acc.pop('password')
            user, created = User.objects.get_or_create(
                username=acc['username'],
                defaults=acc,
            )
            if created:
                user.set_password(pw)
                if acc['role'] == User.Role.ADMIN:
                    user.is_staff = True
                user.save()

        created_apps = 0
        if options.get('demo_apps'):
            created_apps = create_sample_demo_cases()

        self.stdout.write(
            self.style.SUCCESS(
                f'UniDesk seed complete: {Department.objects.count()} departments, '
                f'{ServiceCategory.objects.count()} service categories, '
                f'{UniversityFAQ.objects.count()} FAQs, '
                f'{User.objects.count()} users'
                + (f', {created_apps} sample apps created.' if created_apps else '.')
            )
        )
