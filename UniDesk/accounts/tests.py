from django.test import TestCase
from django.urls import reverse

from .forms import ProfileUpdateForm
from .models import User


class LoginTests(TestCase):
    def test_login_preserves_spaces_in_password(self):
        user = User.objects.create_user(username='student1', password=' secret passphrase ')
        response = self.client.post(reverse('accounts:login'), {
            'identifier': user.username, 'password': ' secret passphrase ',
        })
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.client.session['_auth_user_id'], str(user.pk))

    def test_profile_form_hides_student_fields_for_staff_and_syncs_name(self):
        staff = User.objects.create_user(
            username='staff_prof',
            email='staff_prof@test.edu',
            password='password123',
            full_name='Old Name',
            role=User.Role.STAFF,
        )
        staff_form = ProfileUpdateForm(instance=staff)
        self.assertNotIn('degree_program', staff_form.fields)
        self.assertNotIn('semester', staff_form.fields)

        staff.full_name = 'New Staff Name'
        staff.save()
        staff.refresh_from_db()
        self.assertEqual(staff.first_name, 'New')
        self.assertEqual(staff.last_name, 'Staff Name')

        student = User.objects.create_user(
            username='stud_prof',
            email='stud_prof@test.edu',
            password='password123',
            full_name='Ali Student',
            role=User.Role.STUDENT,
        )
        student_form = ProfileUpdateForm(instance=student)
        self.assertIn('degree_program', student_form.fields)
        self.assertIn('semester', student_form.fields)
