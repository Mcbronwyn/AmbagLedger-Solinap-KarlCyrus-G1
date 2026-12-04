from datetime import date
from decimal import Decimal
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse

from accounts.models import CustomUser
from sections.models import Section, SectionMember
from .models import CollectionDrive, Disbursement, ExpenseCategory, Payment

# Minimal valid 1x1 PNG and JPEG byte payloads for testing BR-14 magic-byte checks
VALID_PNG_BYTES = (
    b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01'
    b'\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf\xc0'
    b'\x00\x00\x03\x01\x01\x00\x18\xdd\x8d\xb0\x00\x00\x00\x00IEND\xaeB`\x82'
)
VALID_JPEG_BYTES = b'\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00\xff\xd9'


class LedgerFullWorkflowTests(TestCase):
    def setUp(self):
        self.treasurer1 = CustomUser.objects.create_user(
            email='t1@cit.edu',
            password='Password123!',
            full_name='Treasurer One',
            role='TREASURER',
        )
        self.treasurer2 = CustomUser.objects.create_user(
            email='t2@cit.edu',
            password='Password123!',
            full_name='Treasurer Two',
            role='TREASURER',
        )
        self.member1 = CustomUser.objects.create_user(
            email='m1@cit.edu',
            password='Password123!',
            full_name='Student One',
            role='MEMBER',
        )
        self.member2 = CustomUser.objects.create_user(
            email='m2@cit.edu',
            password='Password123!',
            full_name='Student Two',
            role='MEMBER',
        )
        self.outsider_member = CustomUser.objects.create_user(
            email='outsider@cit.edu',
            password='Password123!',
            full_name='Outsider Student',
            role='MEMBER',
        )

        self.section = Section.objects.create(
            treasurer=self.treasurer1,
            section_name='CSIT327-G1',
            academic_term='1st Semester 2026-2027',
        )
        self.membership1 = SectionMember.objects.create(
            section=self.section,
            user=self.member1,
            student_id_number='24-1585-601',
        )
        self.membership2 = SectionMember.objects.create(
            section=self.section,
            user=self.member2,
            student_id_number='24-1585-602',
        )
        self.drive = CollectionDrive.objects.create(
            section=self.section,
            title='Lab Manual Printing',
            purpose='Bulk laboratory manual photocopying',
            target_amount=Decimal('150.00'),
            deadline=date(2026, 12, 15),
            status=CollectionDrive.Status.ACTIVE,
        )
        self.category = ExpenseCategory.objects.first()

    # ------------------------------------------------------------------
    # F-04: Collection Drives & BR-06, BR-07, BR-16
    # ------------------------------------------------------------------

    def test_treasurer_can_create_edit_toggle_and_delete_empty_drive(self):
        self.client.force_login(self.treasurer1)

        # Create valid drive
        res = self.client.post(reverse('ledger:drive_create', args=[self.section.section_id]), {
            'title': 'Christmas Class Party',
            'purpose': 'Food and venue',
            'target_amount': '200.00',
            'deadline': '2026-12-20',
            'status': 'ACTIVE',
        })
        created = CollectionDrive.objects.get(title='Christmas Class Party')
        self.assertRedirects(res, reverse('ledger:drive_detail', args=[created.drive_id]))

        # Edit drive
        res_edit = self.client.post(reverse('ledger:drive_update', args=[created.drive_id]), {
            'title': 'Year-End Class Party',
            'purpose': 'Updated purpose',
            'target_amount': '250.00',
            'deadline': '2026-12-22',
            'status': 'ACTIVE',
        })
        self.assertRedirects(res_edit, reverse('ledger:drive_detail', args=[created.drive_id]))
        created.refresh_from_db()
        self.assertEqual(created.title, 'Year-End Class Party')
        self.assertEqual(created.target_amount, Decimal('250.00'))

        # Toggle status requires POST (GET -> 405)
        toggle_url = reverse('ledger:drive_toggle_status', args=[created.drive_id])
        self.assertEqual(self.client.get(toggle_url).status_code, 405)
        self.client.post(toggle_url)
        created.refresh_from_db()
        self.assertEqual(created.status, CollectionDrive.Status.CLOSED)

        # Delete empty drive (GET confirm -> POST delete)
        del_url = reverse('ledger:drive_delete', args=[created.drive_id])
        self.assertEqual(self.client.get(del_url).status_code, 200)
        res_del = self.client.post(del_url)
        self.assertRedirects(res_del, reverse('ledger:drive_list', args=[self.section.section_id]))
        self.assertFalse(CollectionDrive.objects.filter(pk=created.pk).exists())

    def test_drive_rejects_zero_or_negative_target_br06_and_restricts_delete_with_payments_br16(self):
        self.client.force_login(self.treasurer1)

        res_zero = self.client.post(reverse('ledger:drive_create', args=[self.section.section_id]), {
            'title': 'Invalid Zero Drive',
            'target_amount': '0.00',
            'deadline': '2026-12-20',
            'status': 'ACTIVE',
        })
        self.assertEqual(res_zero.status_code, 200)
        self.assertContains(res_zero, 'greater than PHP 0.00')

        # DB constraint BR-06
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                CollectionDrive.objects.create(
                    section=self.section,
                    title='Negative DB Drive',
                    target_amount=Decimal('-10.00'),
                    deadline=date(2026, 12, 20),
                )

        # Add a payment and confirm BR-16 prevents drive deletion
        Payment.objects.create(
            drive=self.drive,
            membership=self.membership1,
            amount_paid=Decimal('50.00'),
        )
        res_del = self.client.post(reverse('ledger:drive_delete', args=[self.drive.drive_id]))
        self.assertRedirects(res_del, reverse('ledger:drive_detail', args=[self.drive.drive_id]))
        self.assertTrue(CollectionDrive.objects.filter(pk=self.drive.pk).exists())

    # ------------------------------------------------------------------
    # F-05 & F-06: Cash Payments, Partial Deductions, Overpayments & Voids
    # ------------------------------------------------------------------

    def test_partial_payments_overpayment_blocking_br09_and_void_recalculation_br11(self):
        self.client.force_login(self.treasurer1)
        log_url = reverse('ledger:payment_create', args=[self.drive.drive_id])

        # 1st partial installment: PHP 100 / 150
        res1 = self.client.post(log_url, {
            'membership': self.membership1.membership_id,
            'amount_paid': '100.00',
            'notes': '1st cash installment',
        })
        self.assertRedirects(res1, reverse('ledger:drive_detail', args=[self.drive.drive_id]))
        self.assertEqual(self.drive.total_collected, Decimal('100.00'))

        # Overpayment attempt: PHP 60 exceeds remaining PHP 50 -> blocked (BR-09)
        res_over = self.client.post(log_url, {
            'membership': self.membership1.membership_id,
            'amount_paid': '60.00',
        })
        self.assertEqual(res_over.status_code, 200)
        self.assertContains(res_over, 'Overpayment blocked')
        self.assertEqual(self.drive.total_collected, Decimal('100.00'))

        # Exact remaining installment: PHP 50 -> now PAID
        res2 = self.client.post(log_url, {
            'membership': self.membership1.membership_id,
            'amount_paid': '50.00',
            'notes': 'Final settlement',
        })
        self.assertRedirects(res2, reverse('ledger:drive_detail', args=[self.drive.drive_id]))
        self.assertEqual(self.drive.total_collected, Decimal('150.00'))

        # Void the PHP 50 payment (BR-11: record retained as VOID, total recalculated to PHP 100)
        payment2 = Payment.objects.filter(amount_paid=Decimal('50.00')).first()
        void_url = reverse('ledger:payment_void', args=[payment2.payment_id])
        res_void = self.client.post(void_url, {'notes': 'Logged twice by mistake'})
        self.assertRedirects(res_void, reverse('ledger:drive_detail', args=[self.drive.drive_id]))

        payment2.refresh_from_db()
        self.assertEqual(payment2.status, Payment.Status.VOID)
        self.assertIn('VOIDED: Logged twice by mistake', payment2.notes)
        self.assertEqual(Payment.objects.filter(drive=self.drive).count(), 2)
        self.assertEqual(self.drive.total_collected, Decimal('100.00'))

        # Voided payment cannot be edited
        edit_void_res = self.client.get(reverse('ledger:payment_update', args=[payment2.payment_id]))
        self.assertRedirects(edit_void_res, reverse('ledger:drive_detail', args=[self.drive.drive_id]))

    def test_payment_void_blocked_if_it_would_cause_negative_cash_balance_br13(self):
        self.client.force_login(self.treasurer1)
        p = Payment.objects.create(
            drive=self.drive,
            membership=self.membership1,
            amount_paid=Decimal('150.00'),
        )
        Disbursement.objects.create(
            drive=self.drive,
            category=self.category,
            title='Printed Manuals',
            vendor_name='CIT Copy Center',
            amount_spent=Decimal('120.00'),
            disbursement_date=date(2026, 12, 1),
            receipt_image='receipt.png',
            receipt_image_data=VALID_PNG_BYTES,
            receipt_content_type='image/png',
        )

        # Voiding PHP 150 would drop collected to 0 < 120 disbursed -> blocked!
        res = self.client.post(reverse('ledger:payment_void', args=[p.payment_id]), {
            'notes': 'Trying to void spent money',
        })
        self.assertRedirects(res, reverse('ledger:drive_detail', args=[self.drive.drive_id]))
        p.refresh_from_db()
        self.assertEqual(p.status, Payment.Status.VALID)

    # ------------------------------------------------------------------
    # F-07 & F-08: Disbursements, Available Balance (BR-13) & Receipt Vault (BR-14)
    # ------------------------------------------------------------------

    def test_disbursement_validates_balance_br13_and_png_jpeg_magic_bytes_br14(self):
        self.client.force_login(self.treasurer1)
        Payment.objects.create(
            drive=self.drive,
            membership=self.membership1,
            amount_paid=Decimal('150.00'),
        )
        disb_url = reverse('ledger:disbursement_create', args=[self.drive.drive_id])

        # Exceeds available balance PHP 150 -> blocked (BR-13)
        res_over = self.client.post(disb_url, {
            'category': self.category.category_id,
            'title': 'Expensive Item',
            'vendor_name': 'Store A',
            'amount_spent': '200.00',
            'disbursement_date': '2026-12-01',
            'receipt_file': SimpleUploadedFile('or.png', VALID_PNG_BYTES, content_type='image/png'),
        })
        self.assertEqual(res_over.status_code, 200)
        self.assertContains(res_over, 'Insufficient drive funds')
        self.assertEqual(Disbursement.objects.count(), 0)

        # Spoofed extension (text disguised as .png) -> blocked by magic-byte check (BR-14)
        res_fake = self.client.post(disb_url, {
            'category': self.category.category_id,
            'title': 'Spoofed Receipt',
            'vendor_name': 'Store B',
            'amount_spent': '50.00',
            'disbursement_date': '2026-12-01',
            'receipt_file': SimpleUploadedFile('fake.png', b'not a real png file', content_type='image/png'),
        })
        self.assertEqual(res_fake.status_code, 200)
        self.assertContains(res_fake, 'Invalid image file content')
        self.assertEqual(Disbursement.objects.count(), 0)

        # Valid JPEG disbursement succeeds
        res_ok = self.client.post(disb_url, {
            'category': self.category.category_id,
            'title': 'Lab Manuals Batch 1',
            'vendor_name': 'CIT Copy Center',
            'amount_spent': '120.00',
            'disbursement_date': '2026-12-01',
            'notes': 'OR #1042',
            'receipt_file': SimpleUploadedFile('or_1042.jpg', VALID_JPEG_BYTES, content_type='image/jpeg'),
        })
        self.assertRedirects(res_ok, reverse('ledger:drive_detail', args=[self.drive.drive_id]))
        disb = Disbursement.objects.first()
        self.assertEqual(disb.amount_spent, Decimal('120.00'))
        self.assertEqual(disb.receipt_content_type, 'image/jpeg')
        self.assertEqual(self.drive.available_balance, Decimal('30.00'))

        # Receipt image RBAC: Owner treasurer (200), enrolled member (200), outsider member (403), foreign treasurer (403)
        receipt_url = reverse('ledger:disbursement_receipt', args=[disb.disbursement_id])
        r_owner = self.client.get(receipt_url)
        self.assertEqual(r_owner.status_code, 200)
        self.assertEqual(r_owner['Content-Type'], 'image/jpeg')

        self.client.force_login(self.member1)
        self.assertEqual(self.client.get(receipt_url).status_code, 200)

        self.client.force_login(self.outsider_member)
        self.assertEqual(self.client.get(receipt_url).status_code, 403)

        self.client.force_login(self.treasurer2)
        self.assertEqual(self.client.get(receipt_url).status_code, 403)

    # ------------------------------------------------------------------
    # F-09 & F-10: Transparency Dashboard, Personal History, CSV Export & IDOR
    # ------------------------------------------------------------------

    def test_member_transparency_dashboard_and_personal_history_f09(self):
        Payment.objects.create(
            drive=self.drive,
            membership=self.membership1,
            amount_paid=Decimal('100.00'),
            notes='Partial cash',
        )
        self.client.force_login(self.member1)

        res = self.client.get(reverse('ledger:member_drive_detail', args=[self.drive.drive_id]))
        self.assertEqual(res.status_code, 200)
        self.assertContains(res, 'Lab Manual Printing')
        self.assertContains(res, 'PARTIAL')
        self.assertContains(res, 'PHP 100.00')

        # Status filter works
        res_paid = self.client.get(reverse('ledger:member_drive_detail', args=[self.drive.drive_id]) + '?payment_status=PAID')
        self.assertEqual(res_paid.status_code, 200)
        self.assertContains(res_paid, 'No students match')

        # Personal payment history view
        res_hist = self.client.get(reverse('ledger:member_payment_history'))
        self.assertEqual(res_hist.status_code, 200)
        self.assertContains(res_hist, 'Lab Manual Printing')
        self.assertContains(res_hist, 'PHP 100.00')

        # Unenrolled member blocked with 403
        self.client.force_login(self.outsider_member)
        self.assertEqual(
            self.client.get(reverse('ledger:member_drive_detail', args=[self.drive.drive_id])).status_code,
            403,
        )

    def test_section_financial_report_and_csv_export_f10_with_formula_sanitization(self):
        Payment.objects.create(
            drive=self.drive,
            membership=self.membership1,
            amount_paid=Decimal('150.00'),
        )
        Disbursement.objects.create(
            drive=self.drive,
            category=self.category,
            title='=SUM(A1:A2) Manual Print',
            vendor_name='CIT Copy Center',
            amount_spent=Decimal('100.00'),
            disbursement_date=date(2026, 12, 1),
            receipt_image='or.png',
            receipt_image_data=VALID_PNG_BYTES,
            receipt_content_type='image/png',
        )

        self.client.force_login(self.treasurer1)
        res_html = self.client.get(reverse('ledger:section_report', args=[self.section.section_id]))
        self.assertEqual(res_html.status_code, 200)
        self.assertContains(res_html, 'PHP 150.00')
        self.assertContains(res_html, 'PHP 100.00')

        res_csv = self.client.get(reverse('ledger:section_report_csv', args=[self.section.section_id]))
        self.assertEqual(res_csv.status_code, 200)
        self.assertIn('text/csv', res_csv['Content-Type'])
        csv_body = res_csv.content.decode('utf-8')
        self.assertIn('AMBAGLEDGER SEMESTER FINANCIAL LEDGER REPORT', csv_body)
        self.assertIn("'=SUM(A1:A2) Manual Print", csv_body)

        # Foreign treasurer & members blocked from report/CSV with 403
        self.client.force_login(self.treasurer2)
        self.assertEqual(self.client.get(reverse('ledger:section_report', args=[self.section.section_id])).status_code, 403)
        self.assertEqual(self.client.get(reverse('ledger:section_report_csv', args=[self.section.section_id])).status_code, 403)

        self.client.force_login(self.member1)
        self.assertEqual(self.client.get(reverse('ledger:section_report', args=[self.section.section_id])).status_code, 403)

    def test_cross_role_and_idor_blocked_across_ledger_routes(self):
        # Foreign treasurer blocked from drive detail, edit, payment log, disbursement log
        self.client.force_login(self.treasurer2)
        for url in (
            reverse('ledger:drive_list', args=[self.section.section_id]),
            reverse('ledger:drive_create', args=[self.section.section_id]),
            reverse('ledger:drive_detail', args=[self.drive.drive_id]),
            reverse('ledger:drive_update', args=[self.drive.drive_id]),
            reverse('ledger:drive_delete', args=[self.drive.drive_id]),
            reverse('ledger:payment_create', args=[self.drive.drive_id]),
            reverse('ledger:disbursement_create', args=[self.drive.drive_id]),
        ):
            self.assertEqual(self.client.get(url).status_code, 403, f'Expected 403 for foreign treasurer on {url}')

        # Member blocked from all treasurer ledger routes
        self.client.force_login(self.member1)
        for url in (
            reverse('ledger:drive_list', args=[self.section.section_id]),
            reverse('ledger:drive_detail', args=[self.drive.drive_id]),
            reverse('ledger:payment_create', args=[self.drive.drive_id]),
            reverse('ledger:disbursement_create', args=[self.drive.drive_id]),
            reverse('ledger:category_list'),
        ):
            self.assertEqual(self.client.get(url).status_code, 403, f'Expected 403 for member on {url}')

        # Treasurer blocked from member-only routes
        self.client.force_login(self.treasurer1)
        self.assertEqual(self.client.get(reverse('ledger:member_drive_detail', args=[self.drive.drive_id])).status_code, 403)
        self.assertEqual(self.client.get(reverse('ledger:member_payment_history')).status_code, 403)

        # Invalid drive ID -> 404
        self.assertEqual(self.client.get(reverse('ledger:drive_detail', args=[99999])).status_code, 404)

    def test_anonymous_users_redirected_to_login_on_all_ledger_urls(self):
        login_url = reverse('accounts:login')
        for url in (
            reverse('ledger:drive_list', args=[self.section.section_id]),
            reverse('ledger:drive_create', args=[self.section.section_id]),
            reverse('ledger:drive_detail', args=[self.drive.drive_id]),
            reverse('ledger:payment_create', args=[self.drive.drive_id]),
            reverse('ledger:disbursement_create', args=[self.drive.drive_id]),
            reverse('ledger:category_list'),
            reverse('ledger:section_report', args=[self.section.section_id]),
            reverse('ledger:section_report_csv', args=[self.section.section_id]),
            reverse('ledger:member_drive_detail', args=[self.drive.drive_id]),
            reverse('ledger:member_payment_history'),
        ):
            res = self.client.get(url)
            self.assertEqual(res.status_code, 302, f'Expected 302 for anonymous on {url}')
            self.assertTrue(res.url.startswith(login_url))

    def test_payment_edit_and_disbursement_edit_delete_workflows(self):
        self.client.force_login(self.treasurer1)
        p = Payment.objects.create(
            drive=self.drive,
            membership=self.membership1,
            amount_paid=Decimal('100.00'),
            notes='Initial',
        )

        # Edit payment to valid amount PHP 120
        res_edit_p = self.client.post(reverse('ledger:payment_update', args=[p.payment_id]), {
            'amount_paid': '120.00',
            'notes': 'Corrected from 100 to 120',
        })
        self.assertRedirects(res_edit_p, reverse('ledger:drive_detail', args=[self.drive.drive_id]))
        p.refresh_from_db()
        self.assertEqual(p.amount_paid, Decimal('120.00'))

        # Create and edit disbursement without replacing receipt image
        d = Disbursement.objects.create(
            drive=self.drive,
            category=self.category,
            title='Original Title',
            vendor_name='Vendor A',
            amount_spent=Decimal('80.00'),
            disbursement_date=date(2026, 12, 1),
            receipt_image='orig.png',
            receipt_image_data=VALID_PNG_BYTES,
            receipt_content_type='image/png',
        )
        res_edit_d = self.client.post(reverse('ledger:disbursement_update', args=[d.disbursement_id]), {
            'category': self.category.category_id,
            'title': 'Updated Title',
            'vendor_name': 'Vendor B',
            'amount_spent': '90.00',
            'disbursement_date': '2026-12-02',
            'notes': 'Updated note',
        })
        self.assertRedirects(res_edit_d, reverse('ledger:drive_detail', args=[self.drive.drive_id]))
        d.refresh_from_db()
        self.assertEqual(d.title, 'Updated Title')
        self.assertEqual(d.receipt_image, 'orig.png')
        self.assertEqual(d.amount_spent, Decimal('90.00'))

        # Delete disbursement (GET confirm -> POST delete)
        del_url = reverse('ledger:disbursement_delete', args=[d.disbursement_id])
        self.assertEqual(self.client.get(del_url).status_code, 200)
        res_del = self.client.post(del_url)
        self.assertRedirects(res_del, reverse('ledger:drive_detail', args=[self.drive.drive_id]))
        self.assertFalse(Disbursement.objects.filter(pk=d.pk).exists())

    def test_expense_category_creation_and_restricted_deletions(self):
        self.client.force_login(self.treasurer1)

        # Create custom category + reject case-insensitive duplicate
        res_cat = self.client.post(reverse('ledger:category_list'), {
            'name': 'Lab Equipment',
            'description': 'Sensors and jumper wires',
        })
        self.assertRedirects(res_cat, reverse('ledger:category_list'))
        res_dup = self.client.post(reverse('ledger:category_list'), {
            'name': 'lab equipment',
            'description': 'Duplicate',
        })
        self.assertEqual(res_dup.status_code, 200)
        self.assertContains(res_dup, 'already exists')

        # Section with linked drive cannot be deleted (ON DELETE RESTRICT)
        res_sec_del = self.client.post(reverse('sections:section_delete', args=[self.section.section_id]))
        self.assertRedirects(res_sec_del, reverse('sections:section_detail', args=[self.section.section_id]))
        self.assertTrue(Section.objects.filter(pk=self.section.pk).exists())

        # Member with linked payment cannot be permanently deleted (ON DELETE RESTRICT)
        Payment.objects.create(
            drive=self.drive,
            membership=self.membership1,
            amount_paid=Decimal('50.00'),
        )
        res_mem_del = self.client.post(
            reverse('sections:remove_member', args=[self.section.section_id, self.membership1.membership_id])
        )
        self.assertRedirects(res_mem_del, reverse('sections:section_detail', args=[self.section.section_id]))
        self.assertTrue(SectionMember.objects.filter(pk=self.membership1.pk).exists())


class PerformanceQueryRegressionTests(TestCase):
    """Guards against N+1 regressions, un-deferred receipt blobs, and extra round-trips."""

    def setUp(self):
        from django.core.cache import cache
        cache.clear()

        self.treasurer = CustomUser.objects.create_user(
            email='perf_treasurer@cit.edu',
            password='Password123!',
            full_name='Perf Treasurer',
            role='TREASURER',
        )
        self.member = CustomUser.objects.create_user(
            email='perf_member@cit.edu',
            password='Password123!',
            full_name='Perf Student',
            role='MEMBER',
        )
        self.new_member = CustomUser.objects.create_user(
            email='perf_empty_member@cit.edu',
            password='Password123!',
            full_name='Unenrolled Student',
            role='MEMBER',
        )
        self.section = Section.objects.create(
            treasurer=self.treasurer,
            section_name='CSIT400-G1',
            academic_term='1st Semester 2026-2027',
        )
        self.membership = SectionMember.objects.create(
            section=self.section,
            user=self.member,
            student_id_number='24-9999-001',
        )
        self.category = ExpenseCategory.objects.first()
        self.drives = []
        for idx in range(5):
            drive = CollectionDrive.objects.create(
                section=self.section,
                title=f'Drive {idx + 1}',
                target_amount=Decimal('200.00'),
                deadline=date(2026, 12, 10 + idx),
                status=CollectionDrive.Status.ACTIVE,
            )
            Payment.objects.create(
                drive=drive,
                membership=self.membership,
                amount_paid=Decimal('150.00'),
            )
            Disbursement.objects.create(
                drive=drive,
                category=self.category,
                title=f'Expense {idx + 1}',
                vendor_name='Campus Store',
                amount_spent=Decimal('50.00'),
                disbursement_date=date(2026, 12, 1),
                receipt_image=f'r{idx}.png',
                receipt_image_data=VALID_PNG_BYTES,
                receipt_content_type='image/png',
            )
            self.drives.append(drive)

    def test_dashboards_and_section_views_stay_within_query_budget(self):
        self.client.force_login(self.treasurer)

        # Treasurer dashboard: user + sections + annotated drives = 3 queries
        with self.assertNumQueries(3):
            res = self.client.get(reverse('accounts:treasurer_dashboard'))
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.context['total_collected'], Decimal('750.00'))
        self.assertEqual(res.context['total_disbursed'], Decimal('250.00'))
        self.assertEqual(res.context['cash_on_hand'], Decimal('500.00'))
        # Sidebar dashboard link points directly to role dashboard (no 302 redirect hop)
        self.assertContains(res, f'href="{reverse("accounts:treasurer_dashboard")}"')

        # Section detail: user + section + memberships + annotated drives = 4 queries
        with self.assertNumQueries(4):
            res = self.client.get(reverse('sections:section_detail', args=[self.section.section_id]))
        self.assertEqual(res.status_code, 200)

        # Drive list: user + section (with active count) + annotated drives = 3 queries
        with self.assertNumQueries(3):
            res = self.client.get(reverse('ledger:drive_list', args=[self.section.section_id]))
        self.assertEqual(res.status_code, 200)

        # Member dashboard: user + memberships + annotated drives + personal paid = 4 queries
        self.client.force_login(self.member)
        with self.assertNumQueries(4):
            res = self.client.get(reverse('accounts:member_dashboard'))
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.context['total_personal_paid'], Decimal('750.00'))
        self.assertContains(res, f'href="{reverse("accounts:member_dashboard")}"')

        # Member section detail: user + section (with active count) + membership + annotated drives = 4 queries
        with self.assertNumQueries(4):
            res = self.client.get(reverse('sections:member_section_detail', args=[self.section.section_id]))
        self.assertEqual(res.status_code, 200)

        # Unenrolled member short-circuits drive & payment queries: user + empty memberships = 2 queries
        self.client.force_login(self.new_member)
        with self.assertNumQueries(2):
            res = self.client.get(reverse('accounts:member_dashboard'))
        self.assertEqual(res.status_code, 200)

    def test_drive_detail_reuses_fetched_rows_and_caches_categories(self):
        from .services import get_expense_categories

        drive = self.drives[0]
        # Warm category cache
        self.assertTrue(len(get_expense_categories()) >= 1)

        # Treasurer drive detail: user + drive + payments + disbursements + memberships = 5 queries
        self.client.force_login(self.treasurer)
        with self.assertNumQueries(5):
            res = self.client.get(reverse('ledger:drive_detail', args=[drive.drive_id]))
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.context['summary']['total_collected'], Decimal('150.00'))
        self.assertEqual(res.context['summary']['total_disbursed'], Decimal('50.00'))

        # Member drive detail: user + drive + memberships + payments + disbursements = 5 queries
        self.client.force_login(self.member)
        with self.assertNumQueries(5):
            res = self.client.get(reverse('ledger:member_drive_detail', args=[drive.drive_id]))
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.context['personal_row']['paid'], Decimal('150.00'))

        # Signal invalidates category cache when a new category is created
        new_cat = ExpenseCategory.objects.create(name='Z-Fresh Category')
        refreshed = get_expense_categories()
        self.assertIn(new_cat.category_id, [c.category_id for c in refreshed])

    def test_section_financial_report_is_constant_queries_and_defers_receipt_blobs(self):
        self.client.force_login(self.treasurer)
        report_url = reverse('ledger:section_report', args=[self.section.section_id])

        # With 5 drives: user + section + memberships + drives + grouped payments + disbursements = 6 queries
        with self.assertNumQueries(6):
            res_five = self.client.get(report_url)
        self.assertEqual(res_five.status_code, 200)
        self.assertEqual(res_five.context['grand_collected'], Decimal('750.00'))
        self.assertEqual(res_five.context['grand_disbursed'], Decimal('250.00'))
        for disb in res_five.context['all_disbursements']:
            self.assertIn('receipt_image_data', disb.get_deferred_fields())

        # Adding 3 more drives must NOT increase the query count (O(1), not O(N))
        for idx in range(5, 8):
            extra_drive = CollectionDrive.objects.create(
                section=self.section,
                title=f'Drive {idx + 1}',
                target_amount=Decimal('100.00'),
                deadline=date(2026, 12, 20 + idx - 5),
                status=CollectionDrive.Status.ACTIVE,
            )
            Payment.objects.create(
                drive=extra_drive,
                membership=self.membership,
                amount_paid=Decimal('100.00'),
            )
            Disbursement.objects.create(
                drive=extra_drive,
                category=self.category,
                title=f'Expense {idx + 1}',
                vendor_name='Campus Store',
                amount_spent=Decimal('25.00'),
                disbursement_date=date(2026, 12, 2),
                receipt_image=f'r{idx}.png',
                receipt_image_data=VALID_PNG_BYTES,
                receipt_content_type='image/png',
            )

        with self.assertNumQueries(6):
            res_eight = self.client.get(report_url)
        self.assertEqual(res_eight.status_code, 200)
        self.assertEqual(res_eight.context['grand_collected'], Decimal('1050.00'))
        self.assertEqual(res_eight.context['grand_disbursed'], Decimal('325.00'))

    def test_disbursement_update_defers_receipt_bytes_and_preserves_existing_receipt(self):
        disb = Disbursement.objects.filter(drive=self.drives[0]).first()
        self.client.force_login(self.treasurer)
        edit_url = reverse('ledger:disbursement_update', args=[disb.disbursement_id])

        res_get = self.client.get(edit_url)
        self.assertEqual(res_get.status_code, 200)
        self.assertIn('receipt_image_data', res_get.context['disbursement'].get_deferred_fields())

        # Editing metadata without re-uploading preserves the stored binary receipt
        res_post = self.client.post(edit_url, {
            'category': self.category.category_id,
            'title': 'Updated Expense Title',
            'vendor_name': 'Campus Store',
            'amount_spent': '60.00',
            'disbursement_date': '2026-12-01',
            'notes': 'Keep existing receipt',
        })
        self.assertRedirects(res_post, reverse('ledger:drive_detail', args=[self.drives[0].drive_id]))
        disb.refresh_from_db()
        self.assertEqual(disb.title, 'Updated Expense Title')
        self.assertEqual(bytes(disb.receipt_image_data), VALID_PNG_BYTES)


