from django.db import IntegrityError, transaction
from django.template.loader import render_to_string
from django.test import TestCase, override_settings
from django.urls import reverse

from accounts.models import CustomUser
from .models import MAX_ACTIVE_STUDENTS, Section, SectionMember


class SectionWorkspaceHardeningTests(TestCase):
    def setUp(self):
        self.treasurer1 = CustomUser.objects.create_user(
            email='treasurer1@cit.edu',
            password='Password123!',
            full_name='Treasurer One',
            role='TREASURER',
        )
        self.treasurer2 = CustomUser.objects.create_user(
            email='treasurer2@cit.edu',
            password='Password123!',
            full_name='Treasurer Two',
            role='TREASURER',
        )
        self.member = CustomUser.objects.create_user(
            email='student1@cit.edu',
            password='Password123!',
            full_name='Student One',
            role='MEMBER',
        )
        self.section = Section.objects.create(
            treasurer=self.treasurer1,
            section_name='CSIT327-G1',
            academic_term='1st Semester 2026-2027',
        )

    def test_anonymous_user_redirected_to_login_for_all_section_urls(self):
        membership = SectionMember.objects.create(
            section=self.section,
            user=self.member,
            student_id_number='24-1585-641',
        )
        protected_urls = [
            reverse('sections:section_list'),
            reverse('sections:section_create'),
            reverse('sections:section_detail', args=[self.section.section_id]),
            reverse('sections:section_update', args=[self.section.section_id]),
            reverse('sections:section_delete', args=[self.section.section_id]),
            reverse('sections:remove_member', args=[self.section.section_id, membership.membership_id]),
            reverse('sections:member_section_list'),
            reverse('sections:join_section'),
            reverse('sections:member_section_detail', args=[self.section.section_id]),
        ]
        login_url = reverse('accounts:login')
        for url in protected_urls:
            res = self.client.get(url)
            self.assertEqual(res.status_code, 302, f'Expected redirect for {url}')
            self.assertTrue(res.url.startswith(login_url), f'Expected login redirect for {url}')

        toggle_url = reverse('sections:toggle_member_status', args=[self.section.section_id, membership.membership_id])
        toggle_res = self.client.post(toggle_url)
        self.assertEqual(toggle_res.status_code, 302)
        self.assertTrue(toggle_res.url.startswith(login_url))

    def test_treasurer_can_create_section_with_unique_invite_code(self):
        self.client.force_login(self.treasurer1)
        response = self.client.post(reverse('sections:section_create'), {
            'section_name': '  CSIT340-G2  ',
            'academic_term': '  2nd Semester 2026-2027  ',
        })
        self.assertEqual(Section.objects.count(), 2)
        created = Section.objects.get(section_name='CSIT340-G2')
        self.assertEqual(created.treasurer, self.treasurer1)
        self.assertEqual(created.academic_term, '2nd Semester 2026-2027')
        self.assertEqual(len(created.invite_code), 8)
        self.assertTrue(created.invite_code.isalnum())
        self.assertRedirects(response, reverse('sections:section_detail', args=[created.section_id]))

    def test_create_section_rejects_blank_short_and_duplicate_inputs(self):
        self.client.force_login(self.treasurer1)

        # Whitespace-only input
        res_blank = self.client.post(reverse('sections:section_create'), {
            'section_name': '   ',
            'academic_term': '   ',
        })
        self.assertEqual(res_blank.status_code, 200)
        self.assertEqual(Section.objects.count(), 1)
        self.assertFormError(res_blank.context['form'], 'section_name', 'This field is required.')

        # Too short input
        res_short = self.client.post(reverse('sections:section_create'), {
            'section_name': 'A',
            'academic_term': '202',
        })
        self.assertEqual(res_short.status_code, 200)
        self.assertEqual(Section.objects.count(), 1)

        # Duplicate (section_name, academic_term) for same treasurer (case-insensitive)
        res_dup = self.client.post(reverse('sections:section_create'), {
            'section_name': 'csit327-g1',
            'academic_term': '1st semester 2026-2027',
        })
        self.assertEqual(res_dup.status_code, 200)
        self.assertEqual(Section.objects.count(), 1)
        self.assertContains(res_dup, 'already manage a section named')

    def test_treasurer_can_update_and_delete_own_section_with_confirmation(self):
        original_code = self.section.invite_code
        self.client.force_login(self.treasurer1)

        edit_res = self.client.post(reverse('sections:section_update', args=[self.section.section_id]), {
            'section_name': 'CSIT327-G1 Updated',
            'academic_term': '1st Semester 2026-2027',
        })
        self.assertRedirects(edit_res, reverse('sections:section_detail', args=[self.section.section_id]))
        self.section.refresh_from_db()
        self.assertEqual(self.section.section_name, 'CSIT327-G1 Updated')
        self.assertEqual(self.section.invite_code, original_code)

        # GET on delete must only show confirmation page and NOT delete the record
        del_get = self.client.get(reverse('sections:section_delete', args=[self.section.section_id]))
        self.assertEqual(del_get.status_code, 200)
        self.assertTemplateUsed(del_get, 'sections/section_confirm_delete.html')
        self.assertEqual(Section.objects.count(), 1)

        # POST on delete removes the section and redirects (PRG)
        del_post = self.client.post(reverse('sections:section_delete', args=[self.section.section_id]))
        self.assertRedirects(del_post, reverse('sections:section_list'))
        self.assertEqual(Section.objects.count(), 0)

    def test_update_section_rejects_invalid_input(self):
        self.client.force_login(self.treasurer1)
        res = self.client.post(reverse('sections:section_update', args=[self.section.section_id]), {
            'section_name': 'X',
            'academic_term': '   ',
        })
        self.assertEqual(res.status_code, 200)
        self.section.refresh_from_db()
        self.assertEqual(self.section.section_name, 'CSIT327-G1')

    def test_member_blocked_from_all_treasurer_urls_with_403(self):
        membership = SectionMember.objects.create(
            section=self.section,
            user=self.member,
            student_id_number='24-1585-641',
        )
        self.client.force_login(self.member)
        treasurer_urls = [
            reverse('sections:section_list'),
            reverse('sections:section_create'),
            reverse('sections:section_detail', args=[self.section.section_id]),
            reverse('sections:section_update', args=[self.section.section_id]),
            reverse('sections:section_delete', args=[self.section.section_id]),
            reverse('sections:remove_member', args=[self.section.section_id, membership.membership_id]),
        ]
        for url in treasurer_urls:
            res = self.client.get(url)
            self.assertEqual(res.status_code, 403, f'Expected 403 for member accessing {url}')

        toggle_url = reverse('sections:toggle_member_status', args=[self.section.section_id, membership.membership_id])
        self.assertEqual(self.client.post(toggle_url).status_code, 403)

    def test_treasurer_blocked_from_member_urls_with_403(self):
        self.client.force_login(self.treasurer1)
        for url in (
            reverse('sections:member_section_list'),
            reverse('sections:join_section'),
            reverse('sections:member_section_detail', args=[self.section.section_id]),
        ):
            res = self.client.get(url)
            self.assertEqual(res.status_code, 403, f'Expected 403 for treasurer accessing {url}')

    def test_other_treasurer_blocked_from_foreign_section_and_roster_actions_with_403(self):
        membership = SectionMember.objects.create(
            section=self.section,
            user=self.member,
            student_id_number='24-1585-641',
        )
        self.client.force_login(self.treasurer2)

        for url_name in ('sections:section_detail', 'sections:section_update', 'sections:section_delete'):
            url = reverse(url_name, args=[self.section.section_id])
            self.assertEqual(self.client.get(url).status_code, 403)
            self.assertEqual(self.client.post(url, {
                'section_name': 'Hijacked',
                'academic_term': 'Hijacked Term',
            }).status_code, 403)

        toggle_url = reverse('sections:toggle_member_status', args=[self.section.section_id, membership.membership_id])
        remove_url = reverse('sections:remove_member', args=[self.section.section_id, membership.membership_id])
        self.assertEqual(self.client.post(toggle_url).status_code, 403)
        self.assertEqual(self.client.get(remove_url).status_code, 403)
        self.assertEqual(self.client.post(remove_url).status_code, 403)

        # Ensure original records remain untouched
        self.section.refresh_from_db()
        membership.refresh_from_db()
        self.assertEqual(self.section.section_name, 'CSIT327-G1')
        self.assertTrue(membership.is_active)
        self.assertEqual(SectionMember.objects.count(), 1)

    def test_invalid_section_and_membership_ids_return_404(self):
        self.client.force_login(self.treasurer1)
        for url in (
            reverse('sections:section_detail', args=[99999]),
            reverse('sections:section_update', args=[99999]),
            reverse('sections:section_delete', args=[99999]),
            reverse('sections:remove_member', args=[self.section.section_id, 99999]),
        ):
            self.assertEqual(self.client.get(url).status_code, 404)

        toggle_url = reverse('sections:toggle_member_status', args=[self.section.section_id, 99999])
        self.assertEqual(self.client.post(toggle_url).status_code, 404)

    def test_section_list_uses_annotated_query_without_n_plus_one(self):
        for i in range(4):
            sec = Section.objects.create(
                treasurer=self.treasurer1,
                section_name=f'CSIT30{i}-G1',
                academic_term='1st Semester 2026-2027',
            )
            student = CustomUser.objects.create_user(
                email=f'roster{i}@cit.edu',
                password='Password123!',
                full_name=f'Roster Student {i}',
                role='MEMBER',
            )
            SectionMember.objects.create(
                section=sec,
                user=student,
                student_id_number=f'24-1000-00{i}',
            )

        self.client.force_login(self.treasurer1)
        # Session + user auth + annotated sections list query = 3 queries (constant regardless of section count)
        with self.assertNumQueries(3):
            res = self.client.get(reverse('sections:section_list'))
        self.assertEqual(res.status_code, 200)
        self.assertContains(res, f'1 / {MAX_ACTIVE_STUDENTS}')

    def test_database_check_constraints_block_empty_section_fields(self):
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Section.objects.create(
                    treasurer=self.treasurer1,
                    section_name='',
                    academic_term='1st Semester 2026-2027',
                    invite_code='ABC12345',
                )


class MemberOnboardingHardeningTests(TestCase):
    def setUp(self):
        self.treasurer = CustomUser.objects.create_user(
            email='treasurer@cit.edu',
            password='Password123!',
            full_name='Class Treasurer',
            role='TREASURER',
        )
        self.member = CustomUser.objects.create_user(
            email='karl@cit.edu',
            password='Password123!',
            full_name='Karl Cyrus Solinap',
            role='MEMBER',
        )
        self.other_member = CustomUser.objects.create_user(
            email='other@cit.edu',
            password='Password123!',
            full_name='Other Student',
            role='MEMBER',
        )
        self.section = Section.objects.create(
            treasurer=self.treasurer,
            section_name='CSIT327-G1',
            academic_term='1st Semester 2026-2027',
        )

    def test_member_can_join_section_via_case_insensitive_invite_code(self):
        self.client.force_login(self.member)
        response = self.client.post(reverse('sections:join_section'), {
            'invite_code': self.section.invite_code.lower(),
            'student_id_number': '24-1585-641',
        })
        self.assertEqual(SectionMember.objects.count(), 1)
        membership = SectionMember.objects.first()
        self.assertEqual(membership.user, self.member)
        self.assertEqual(membership.student_id_number, '24-1585-641')
        self.assertTrue(membership.is_active)
        self.assertRedirects(response, reverse('sections:member_section_detail', args=[self.section.section_id]))

    def test_join_section_rejects_invalid_invite_code_and_malformed_student_id(self):
        self.client.force_login(self.member)

        # Nonexistent invite code
        res_bad_code = self.client.post(reverse('sections:join_section'), {
            'invite_code': 'ZZZZ9999',
            'student_id_number': '24-1585-641',
        })
        self.assertEqual(res_bad_code.status_code, 200)
        self.assertContains(res_bad_code, 'Invalid invite code')
        self.assertEqual(SectionMember.objects.count(), 0)

        # Non-alphanumeric invite code
        res_symbol_code = self.client.post(reverse('sections:join_section'), {
            'invite_code': 'ABC-123!',
            'student_id_number': '24-1585-641',
        })
        self.assertEqual(res_symbol_code.status_code, 200)
        self.assertContains(res_symbol_code, 'only letters and numbers')

        # Malformed student ID with script/special chars
        res_bad_id = self.client.post(reverse('sections:join_section'), {
            'invite_code': self.section.invite_code,
            'student_id_number': '<script>1</script>',
        })
        self.assertEqual(res_bad_id.status_code, 200)
        self.assertContains(res_bad_id, 'only contain letters, digits, and hyphens')
        self.assertEqual(SectionMember.objects.count(), 0)

    def test_duplicate_section_enrollment_blocked_for_active_and_removed_members_br04(self):
        membership = SectionMember.objects.create(
            section=self.section,
            user=self.member,
            student_id_number='24-1585-641',
        )
        self.client.force_login(self.member)

        res_active = self.client.post(reverse('sections:join_section'), {
            'invite_code': self.section.invite_code,
            'student_id_number': '24-1585-641',
        })
        self.assertEqual(res_active.status_code, 200)
        self.assertContains(res_active, 'already enrolled')
        self.assertEqual(SectionMember.objects.count(), 1)

        # Also blocked if treasurer deactivated the student
        membership.is_active = False
        membership.save(update_fields=['is_active'])
        res_removed = self.client.post(reverse('sections:join_section'), {
            'invite_code': self.section.invite_code,
            'student_id_number': '24-1585-999',
        })
        self.assertEqual(res_removed.status_code, 200)
        self.assertContains(res_removed, 'marked as Removed')
        self.assertEqual(SectionMember.objects.count(), 1)

    def test_duplicate_student_id_within_same_section_blocked(self):
        SectionMember.objects.create(
            section=self.section,
            user=self.member,
            student_id_number='24-1585-641',
        )
        self.client.force_login(self.other_member)
        res = self.client.post(reverse('sections:join_section'), {
            'invite_code': self.section.invite_code,
            'student_id_number': '24-1585-641',
        })
        self.assertEqual(res.status_code, 200)
        self.assertContains(res, 'already registered in')
        self.assertEqual(SectionMember.objects.count(), 1)

    def test_unenrolled_member_blocked_from_viewing_foreign_section_detail_with_403(self):
        self.client.force_login(self.other_member)
        res = self.client.get(reverse('sections:member_section_detail', args=[self.section.section_id]))
        self.assertEqual(res.status_code, 403)

    def test_fifty_active_student_limit_enforced_on_join_and_reactivation_br05(self):
        for i in range(MAX_ACTIVE_STUDENTS):
            student = CustomUser.objects.create_user(
                email=f'student{i}@cit.edu',
                password='Password123!',
                full_name=f'Student {i}',
                role='MEMBER',
            )
            SectionMember.objects.create(
                section=self.section,
                user=student,
                student_id_number=f'24-0000-{i:03d}',
            )

        # 51st student cannot join
        self.client.force_login(self.member)
        res_join = self.client.post(reverse('sections:join_section'), {
            'invite_code': self.section.invite_code,
            'student_id_number': '24-1585-641',
        })
        self.assertEqual(res_join.status_code, 200)
        self.assertContains(res_join, f'maximum capacity of {MAX_ACTIVE_STUDENTS}')
        self.assertEqual(self.section.active_member_count, MAX_ACTIVE_STUDENTS)

        # Deactivated 51st membership cannot be reactivated while 50 are active
        inactive_member = SectionMember.objects.create(
            section=self.section,
            user=self.other_member,
            student_id_number='24-9999-999',
            is_active=False,
        )
        self.client.force_login(self.treasurer)
        toggle_url = reverse('sections:toggle_member_status', args=[self.section.section_id, inactive_member.membership_id])
        res_reactivate = self.client.post(toggle_url)
        self.assertRedirects(res_reactivate, reverse('sections:section_detail', args=[self.section.section_id]))
        inactive_member.refresh_from_db()
        self.assertFalse(inactive_member.is_active)
        self.assertEqual(self.section.active_member_count, MAX_ACTIVE_STUDENTS)

    def test_treasurer_toggle_requires_post_and_remove_requires_confirmation_then_post(self):
        membership = SectionMember.objects.create(
            section=self.section,
            user=self.member,
            student_id_number='24-1585-641',
        )
        self.client.force_login(self.treasurer)

        # GET on toggle_member_status must be rejected with 405 Method Not Allowed
        toggle_url = reverse('sections:toggle_member_status', args=[self.section.section_id, membership.membership_id])
        self.assertEqual(self.client.get(toggle_url).status_code, 405)

        # POST toggles active -> removed -> active
        self.client.post(toggle_url)
        membership.refresh_from_db()
        self.assertFalse(membership.is_active)

        self.client.post(toggle_url)
        membership.refresh_from_db()
        self.assertTrue(membership.is_active)

        # GET on remove_member displays confirmation page and keeps record intact
        remove_url = reverse('sections:remove_member', args=[self.section.section_id, membership.membership_id])
        res_confirm = self.client.get(remove_url)
        self.assertEqual(res_confirm.status_code, 200)
        self.assertTemplateUsed(res_confirm, 'sections/member_confirm_remove.html')
        self.assertEqual(SectionMember.objects.count(), 1)

        # POST on remove_member deletes the membership and redirects
        res_remove = self.client.post(remove_url)
        self.assertRedirects(res_remove, reverse('sections:section_detail', args=[self.section.section_id]))
        self.assertEqual(SectionMember.objects.count(), 0)

    def test_database_check_constraint_blocks_empty_student_id(self):
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                SectionMember.objects.create(
                    section=self.section,
                    user=self.member,
                    student_id_number='',
                )


class CustomErrorPagesTests(TestCase):
    @override_settings(DEBUG=False, ALLOWED_HOSTS=['testserver'])
    def test_custom_404_page_rendered_when_debug_is_false(self):
        response = self.client.get('/this-route-does-not-exist/')
        self.assertEqual(response.status_code, 404)
        self.assertTemplateUsed(response, '404.html')
        self.assertContains(response, 'Page or Record Not Found', status_code=404)
        self.assertNotContains(response, 'Traceback', status_code=404)

    def test_custom_500_template_renders_standalone_without_context(self):
        html = render_to_string('500.html', {})
        self.assertIn('500 Server Error', html)
        self.assertIn('Something Went Wrong', html)
        self.assertIn('Return to AmbagLedger', html)
