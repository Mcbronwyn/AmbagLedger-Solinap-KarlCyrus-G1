from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse

from .models import CustomUser


class AccountsStandardFeatureTests(TestCase):
    def setUp(self):
        self.treasurer = CustomUser.objects.create_user(
            email='Treasurer.Lead@CIT.EDU',
            password='Password123!',
            full_name='Heart Solinap',
            role='TREASURER',
            contact_number='09171234567',
        )
        self.member = CustomUser.objects.create_user(
            email='member.one@cit.edu',
            password='Password123!',
            full_name='Jam Magsaysay',
            role='MEMBER',
        )

    def test_create_user_normalizes_full_email_to_lowercase(self):
        self.assertEqual(self.treasurer.email, 'treasurer.lead@cit.edu')

    def test_registration_valid_and_duplicate_email_blocked_br01(self):
        register_url = reverse('accounts:register')
        res = self.client.post(register_url, {
            'full_name': 'New Student',
            'email': 'New.Student@cit.edu',
            'contact_number': '0918-555-1234',
            'role': 'MEMBER',
            'password1': 'StrongPass123!',
            'password2': 'StrongPass123!',
        })
        self.assertRedirects(res, reverse('accounts:login'))
        self.assertTrue(CustomUser.objects.filter(email='new.student@cit.edu').exists())

        # Case-insensitive duplicate email must be rejected (BR-01)
        res_dup = self.client.post(register_url, {
            'full_name': 'Another Student',
            'email': 'NEW.STUDENT@CIT.EDU',
            'contact_number': '',
            'role': 'MEMBER',
            'password1': 'StrongPass123!',
            'password2': 'StrongPass123!',
        })
        self.assertEqual(res_dup.status_code, 200)
        self.assertContains(res_dup, 'already exists')

    def test_registration_rejects_invalid_contact_number(self):
        res = self.client.post(reverse('accounts:register'), {
            'full_name': 'Bad Phone User',
            'email': 'badphone@cit.edu',
            'contact_number': 'abc!!!',
            'role': 'MEMBER',
            'password1': 'StrongPass123!',
            'password2': 'StrongPass123!',
        })
        self.assertEqual(res.status_code, 200)
        self.assertContains(res, 'Enter a valid contact number')
        self.assertFalse(CustomUser.objects.filter(email='badphone@cit.edu').exists())

    def test_login_valid_case_insensitive_and_invalid_credentials(self):
        login_url = reverse('accounts:login')

        res_bad = self.client.post(login_url, {
            'email': 'treasurer.lead@cit.edu',
            'password': 'WrongPassword!',
        })
        self.assertEqual(res_bad.status_code, 200)
        self.assertContains(res_bad, 'Invalid email address or password')

        res_ok = self.client.post(login_url, {
            'email': 'TREASURER.LEAD@cit.edu',
            'password': 'Password123!',
        })
        self.assertRedirects(res_ok, reverse('accounts:dashboard'), fetch_redirect_response=False)

    def test_logout_enforces_post_only(self):
        self.client.force_login(self.member)
        logout_url = reverse('accounts:logout')

        # GET must not log the user out
        self.assertEqual(self.client.get(logout_url).status_code, 405)

        # POST terminates session and redirects to login
        res = self.client.post(logout_url)
        self.assertRedirects(res, reverse('accounts:login'))
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_role_based_dashboards_and_cross_role_403(self):
        self.client.force_login(self.treasurer)
        self.assertRedirects(self.client.get(reverse('accounts:dashboard')), reverse('accounts:treasurer_dashboard'))
        self.assertEqual(self.client.get(reverse('accounts:member_dashboard')).status_code, 403)

        self.client.force_login(self.member)
        self.assertRedirects(self.client.get(reverse('accounts:dashboard')), reverse('accounts:member_dashboard'))
        self.assertEqual(self.client.get(reverse('accounts:treasurer_dashboard')).status_code, 403)

    def test_profile_self_update_and_duplicate_email_prevention(self):
        profile_url = reverse('accounts:profile')
        # Anonymous blocked
        self.assertEqual(self.client.get(profile_url).status_code, 302)

        self.client.force_login(self.member)
        # Cannot steal another user's email
        res_dup = self.client.post(profile_url, {
            'full_name': 'Jam Updated',
            'email': self.treasurer.email,
            'contact_number': '09170001111',
        })
        self.assertEqual(res_dup.status_code, 200)
        self.assertContains(res_dup, 'Another account is already registered')

        # Valid self-update succeeds
        res_ok = self.client.post(profile_url, {
            'full_name': 'Jam Magsaysay Jr.',
            'email': self.member.email,
            'contact_number': '09170001111',
        })
        self.assertRedirects(res_ok, profile_url)
        self.member.refresh_from_db()
        self.assertEqual(self.member.full_name, 'Jam Magsaysay Jr.')
        self.assertEqual(self.member.contact_number, '09170001111')

    def test_database_role_check_constraint_br02(self):
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                CustomUser.objects.create_user(
                    email='invalid.role@cit.edu',
                    password='Password123!',
                    full_name='Invalid Role',
                    role='ADMIN',
                )
