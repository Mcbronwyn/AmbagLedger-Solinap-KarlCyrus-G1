import csv
import re
from decimal import Decimal
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Count, Q, RestrictedError, Sum, Value
from django.db.models.functions import Coalesce
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from accounts.decorators import member_required, treasurer_required
from sections.models import Section, SectionMember
from .forms import (
    CollectionDriveForm,
    DisbursementForm,
    ExpenseCategoryForm,
    PaymentEditForm,
    PaymentForm,
    PaymentVoidForm,
)
from .models import CollectionDrive, Disbursement, ExpenseCategory, Payment
from .services import (
    get_drive_disbursements_qs,
    get_annotated_section_drives,
    get_drive_financial_summary,
    get_expense_categories,
    get_section_financial_report,
    get_section_memberships,
    sanitize_csv_cell,
)

ZERO = Decimal('0.00')


def _get_owned_section_or_403(request, section_id, with_active_count=False):
    qs = Section.objects.select_related('treasurer')
    if with_active_count:
        qs = qs.annotate(
            annotated_active_count=Count('memberships', filter=Q(memberships__is_active=True)),
        )
    section = get_object_or_404(qs, section_id=section_id)
    if section.treasurer_id != request.user.user_id:
        return None, render(request, '403.html', {'required_role': 'Section Owner (Treasurer)'}, status=403)
    return section, None


def _get_owned_drive_or_403(request, drive_id):
    drive = get_object_or_404(
        CollectionDrive.objects.select_related('section', 'section__treasurer'),
        drive_id=drive_id,
    )
    if drive.section.treasurer_id != request.user.user_id:
        return None, render(request, '403.html', {'required_role': 'Section Owner (Treasurer)'}, status=403)
    return drive, None


# ---------------------------------------------------------------------------
# TREASURER: COLLECTION DRIVES (F-04)
# ---------------------------------------------------------------------------

@login_required
@treasurer_required
def drive_list(request, section_id):
    section, forbidden = _get_owned_section_or_403(request, section_id, with_active_count=True)
    if forbidden:
        return forbidden

    status_filter = request.GET.get('status', '').strip().upper()
    if status_filter not in ('ACTIVE', 'CLOSED'):
        status_filter = ''

    drives, active_count = get_annotated_section_drives(
        section,
        status_filter=status_filter,
        active_count=section.annotated_active_count,
    )

    return render(request, 'ledger/drive_list.html', {
        'section': section,
        'drives': drives,
        'active_count': active_count,
        'status_filter': status_filter,
    })


@login_required
@treasurer_required
def drive_create(request, section_id):
    section, forbidden = _get_owned_section_or_403(request, section_id)
    if forbidden:
        return forbidden

    if request.method == 'POST':
        form = CollectionDriveForm(request.POST, section=section)
        if form.is_valid():
            with transaction.atomic():
                drive = form.save(commit=False)
                drive.section = section
                drive.save()
            messages.success(request, f'Collection drive "{drive.title}" created successfully!')
            return redirect('ledger:drive_detail', drive_id=drive.drive_id)
        messages.error(request, 'Could not create collection drive. Please fix the errors below.')
    else:
        form = CollectionDriveForm(section=section)

    return render(request, 'ledger/drive_form.html', {
        'section': section,
        'form': form,
        'is_edit': False,
    })


@login_required
@treasurer_required
def drive_detail(request, drive_id):
    drive, forbidden = _get_owned_drive_or_403(request, drive_id)
    if forbidden:
        return forbidden

    # Fetch payments and disbursements once and reuse them for both the summary
    # metrics and the tables, instead of re-querying the same rows.
    payments = list(
        Payment.objects.filter(drive=drive)
        .select_related('membership', 'membership__user')
    )
    all_disbursements = list(get_drive_disbursements_qs(drive=drive))
    summary = get_drive_financial_summary(drive, payments=payments, disbursements=all_disbursements)

    # SHOULD HAVE: Filter roster by payment status (PAID / PARTIAL / PENDING)
    roster_filter = request.GET.get('payment_status', '').strip().upper()
    if roster_filter in ('PAID', 'PARTIAL', 'PENDING'):
        filtered_roster = [r for r in summary['roster_rows'] if r['payment_status'] == roster_filter]
    else:
        roster_filter = ''
        filtered_roster = summary['roster_rows']

    # SHOULD HAVE: Filter disbursements by expense category
    category_filter = request.GET.get('category', '').strip()
    selected_category_id = None
    disbursements = all_disbursements
    if category_filter.isdigit():
        selected_category_id = int(category_filter)
        disbursements = [d for d in all_disbursements if d.category_id == selected_category_id]
    categories = get_expense_categories()

    return render(request, 'ledger/drive_detail.html', {
        'drive': drive,
        'section': drive.section,
        'summary': summary,
        'roster_rows': filtered_roster,
        'roster_filter': roster_filter,
        'payments': payments,
        'disbursements': disbursements,
        'categories': categories,
        'selected_category_id': selected_category_id,
    })


@login_required
@treasurer_required
def drive_update(request, drive_id):
    drive, forbidden = _get_owned_drive_or_403(request, drive_id)
    if forbidden:
        return forbidden

    if request.method == 'POST':
        form = CollectionDriveForm(request.POST, instance=drive, section=drive.section)
        if form.is_valid():
            with transaction.atomic():
                form.save()
            messages.success(request, f'Collection drive "{drive.title}" updated.')
            return redirect('ledger:drive_detail', drive_id=drive.drive_id)
        messages.error(request, 'Could not update collection drive. Please fix the errors below.')
    else:
        form = CollectionDriveForm(instance=drive, section=drive.section)

    return render(request, 'ledger/drive_form.html', {
        'section': drive.section,
        'drive': drive,
        'form': form,
        'is_edit': True,
    })


@login_required
@treasurer_required
@require_POST
def drive_toggle_status(request, drive_id):
    drive, forbidden = _get_owned_drive_or_403(request, drive_id)
    if forbidden:
        return forbidden

    with transaction.atomic():
        locked = CollectionDrive.objects.select_for_update().get(pk=drive.pk)
        locked.status = (
            CollectionDrive.Status.CLOSED
            if locked.status == CollectionDrive.Status.ACTIVE
            else CollectionDrive.Status.ACTIVE
        )
        locked.save(update_fields=['status'])

    messages.success(request, f'Drive "{locked.title}" status updated to {locked.get_status_display()}.')
    return redirect('ledger:drive_detail', drive_id=locked.drive_id)


@login_required
@treasurer_required
def drive_delete(request, drive_id):
    drive, forbidden = _get_owned_drive_or_403(request, drive_id)
    if forbidden:
        return forbidden

    payment_count = drive.payments.count()
    disbursement_count = drive.disbursements.count()

    if request.method == 'POST':
        title = drive.title
        section_id = drive.section_id
        try:
            with transaction.atomic():
                drive.delete()
            messages.success(request, f'Collection drive "{title}" has been deleted.')
            return redirect('ledger:drive_list', section_id=section_id)
        except RestrictedError:
            messages.error(
                request,
                f'Cannot delete "{title}" because it contains recorded payments or disbursements (BR-16). '
                f'Close the drive instead to preserve audit history.',
            )
            return redirect('ledger:drive_detail', drive_id=drive.drive_id)

    return render(request, 'ledger/drive_confirm_delete.html', {
        'drive': drive,
        'section': drive.section,
        'payment_count': payment_count,
        'disbursement_count': disbursement_count,
    })


# ---------------------------------------------------------------------------
# TREASURER: CASH PAYMENT LOGGING & VOID / CORRECTION (F-05 & F-06)
# ---------------------------------------------------------------------------

@login_required
@treasurer_required
def payment_create(request, drive_id):
    drive, forbidden = _get_owned_drive_or_403(request, drive_id)
    if forbidden:
        return forbidden

    if not drive.is_active:
        messages.error(request, 'This collection drive is CLOSED and no longer accepts new payments.')
        return redirect('ledger:drive_detail', drive_id=drive.drive_id)

    initial = {}
    preselected = request.GET.get('membership', '').strip()
    if preselected.isdigit():
        initial['membership'] = int(preselected)

    if request.method == 'POST':
        form = PaymentForm(request.POST, drive=drive)
        if form.is_valid():
            membership = form.cleaned_data['membership']
            amount = form.cleaned_data['amount_paid']
            notes = form.cleaned_data.get('notes') or None

            with transaction.atomic():
                locked_drive = CollectionDrive.objects.select_for_update().get(pk=drive.pk)
                if not locked_drive.is_active:
                    messages.error(request, 'Cannot log payment: collection drive was closed.')
                    return redirect('ledger:drive_detail', drive_id=locked_drive.drive_id)

                already_paid = (
                    Payment.objects.filter(
                        drive=locked_drive,
                        membership=membership,
                        status=Payment.Status.VALID,
                    ).aggregate(total=Coalesce(Sum('amount_paid'), Value(ZERO)))['total']
                )
                if already_paid + amount > locked_drive.target_amount:
                    remaining = max(locked_drive.target_amount - already_paid, ZERO)
                    messages.error(
                        request,
                        f'Overpayment blocked (BR-09): remaining balance for {membership.user.full_name} is PHP {remaining:.2f}.',
                    )
                    return redirect('ledger:payment_create', drive_id=locked_drive.drive_id)

                Payment.objects.create(
                    drive=locked_drive,
                    membership=membership,
                    amount_paid=amount,
                    status=Payment.Status.VALID,
                    notes=notes,
                )
                new_remaining = max(locked_drive.target_amount - (already_paid + amount), ZERO)

            messages.success(
                request,
                f'Logged PHP {amount:.2f} cash payment for {membership.user.full_name}. '
                f'Remaining balance: PHP {new_remaining:.2f}.',
            )
            return redirect('ledger:drive_detail', drive_id=drive.drive_id)
        messages.error(request, 'Could not log cash payment. Please review the errors below.')
    else:
        form = PaymentForm(drive=drive, initial=initial)

    return render(request, 'ledger/payment_form.html', {
        'drive': drive,
        'section': drive.section,
        'form': form,
        'is_edit': False,
    })


@login_required
@treasurer_required
def payment_update(request, payment_id):
    payment = get_object_or_404(
        Payment.objects.select_related('drive', 'drive__section', 'membership', 'membership__user'),
        payment_id=payment_id,
    )
    if payment.drive.section.treasurer_id != request.user.user_id:
        return render(request, '403.html', {'required_role': 'Section Owner (Treasurer)'}, status=403)

    if not payment.is_valid:
        messages.error(request, 'Voided transactions are permanently preserved for auditing and cannot be edited (BR-11).')
        return redirect('ledger:drive_detail', drive_id=payment.drive_id)

    if request.method == 'POST':
        form = PaymentEditForm(request.POST, instance=payment)
        if form.is_valid():
            with transaction.atomic():
                locked_drive = CollectionDrive.objects.select_for_update().get(pk=payment.drive_id)
                locked_payment = Payment.objects.select_for_update().get(pk=payment.pk)
                if not locked_payment.is_valid:
                    messages.error(request, 'This payment was already voided.')
                    return redirect('ledger:drive_detail', drive_id=locked_drive.drive_id)

                new_amount = form.cleaned_data['amount_paid']
                other_student_paid = (
                    Payment.objects.filter(
                        drive=locked_drive,
                        membership=locked_payment.membership,
                        status=Payment.Status.VALID,
                    )
                    .exclude(pk=locked_payment.pk)
                    .aggregate(total=Coalesce(Sum('amount_paid'), Value(ZERO)))['total']
                )
                if other_student_paid + new_amount > locked_drive.target_amount:
                    messages.error(request, 'Overpayment blocked (BR-09).')
                    return redirect('ledger:payment_update', payment_id=locked_payment.payment_id)

                other_drive_paid = (
                    Payment.objects.filter(drive=locked_drive, status=Payment.Status.VALID)
                    .exclude(pk=locked_payment.pk)
                    .aggregate(total=Coalesce(Sum('amount_paid'), Value(ZERO)))['total']
                )
                if other_drive_paid + new_amount < locked_drive.total_disbursed:
                    messages.error(
                        request,
                        'Cannot reduce payment below total disbursed funds (BR-13).',
                    )
                    return redirect('ledger:payment_update', payment_id=locked_payment.payment_id)

                locked_payment.amount_paid = new_amount
                locked_payment.notes = form.cleaned_data.get('notes') or None
                locked_payment.save(update_fields=['amount_paid', 'notes'])

            messages.success(
                request,
                f'Updated payment #{payment.payment_id} for {payment.membership.user.full_name} to PHP {new_amount:.2f}.',
            )
            return redirect('ledger:drive_detail', drive_id=payment.drive_id)
        messages.error(request, 'Could not update payment. Please fix the errors below.')
    else:
        form = PaymentEditForm(instance=payment)

    return render(request, 'ledger/payment_form.html', {
        'drive': payment.drive,
        'section': payment.drive.section,
        'payment': payment,
        'form': form,
        'is_edit': True,
    })


@login_required
@treasurer_required
def payment_void(request, payment_id):
    payment = get_object_or_404(
        Payment.objects.select_related('drive', 'drive__section', 'membership', 'membership__user'),
        payment_id=payment_id,
    )
    if payment.drive.section.treasurer_id != request.user.user_id:
        return render(request, '403.html', {'required_role': 'Section Owner (Treasurer)'}, status=403)

    if not payment.is_valid:
        messages.info(request, f'Payment #{payment.payment_id} is already voided.')
        return redirect('ledger:drive_detail', drive_id=payment.drive_id)

    if request.method == 'POST':
        form = PaymentVoidForm(request.POST)
        if form.is_valid():
            reason = form.cleaned_data['notes']
            with transaction.atomic():
                locked_drive = CollectionDrive.objects.select_for_update().get(pk=payment.drive_id)
                locked_payment = Payment.objects.select_for_update().get(pk=payment.pk)
                if not locked_payment.is_valid:
                    messages.info(request, f'Payment #{locked_payment.payment_id} is already voided.')
                    return redirect('ledger:drive_detail', drive_id=locked_drive.drive_id)

                # BR-13 guard: voiding cannot make available cash balance negative
                new_collected = locked_drive.total_collected - locked_payment.amount_paid
                total_disbursed = locked_drive.total_disbursed
                if new_collected < total_disbursed:
                    messages.error(
                        request,
                        f'Cannot void PHP {locked_payment.amount_paid:.2f}: remaining collected funds '
                        f'(PHP {new_collected:.2f}) would be lower than already disbursed expenses '
                        f'(PHP {total_disbursed:.2f}) (BR-13).',
                    )
                    return redirect('ledger:drive_detail', drive_id=locked_drive.drive_id)

                locked_payment.status = Payment.Status.VOID
                prior_notes = f'{locked_payment.notes} | ' if locked_payment.notes else ''
                locked_payment.notes = f'{prior_notes}VOIDED: {reason}'
                locked_payment.save(update_fields=['status', 'notes'])

            messages.success(
                request,
                f'Payment #{payment.payment_id} (PHP {payment.amount_paid:.2f}) marked as VOID. '
                f'Student arrears and drive totals have been recalculated.',
            )
            return redirect('ledger:drive_detail', drive_id=payment.drive_id)
        messages.error(request, 'Please provide a reason for voiding this payment.')
    else:
        form = PaymentVoidForm()

    return render(request, 'ledger/payment_confirm_void.html', {
        'drive': payment.drive,
        'section': payment.drive.section,
        'payment': payment,
        'form': form,
    })


# ---------------------------------------------------------------------------
# TREASURER: DISBURSEMENTS, RECEIPT VAULT & CATEGORIES (F-07 & F-08)
# ---------------------------------------------------------------------------

@login_required
@treasurer_required
def disbursement_create(request, drive_id):
    drive, forbidden = _get_owned_drive_or_403(request, drive_id)
    if forbidden:
        return forbidden

    if request.method == 'POST':
        form = DisbursementForm(request.POST, request.FILES, drive=drive)
        if form.is_valid():
            filename, content_type, raw_bytes = form.cleaned_data['receipt_file']
            amount = form.cleaned_data['amount_spent']

            with transaction.atomic():
                locked_drive = CollectionDrive.objects.select_for_update().get(pk=drive.pk)
                available = locked_drive.available_balance
                if amount > available:
                    messages.error(
                        request,
                        f'Insufficient drive funds (BR-13): available balance is PHP {available:.2f}.',
                    )
                    return redirect('ledger:disbursement_create', drive_id=locked_drive.drive_id)

                disbursement = form.save(commit=False)
                disbursement.drive = locked_drive
                disbursement.receipt_image = filename
                disbursement.receipt_content_type = content_type
                disbursement.receipt_image_data = raw_bytes
                disbursement.save()

            messages.success(
                request,
                f'Disbursement "{disbursement.title}" (PHP {disbursement.amount_spent:.2f}) logged with receipt proof.',
            )
            return redirect('ledger:drive_detail', drive_id=drive.drive_id)
        messages.error(request, 'Could not log disbursement. Please correct the highlighted errors.')
    else:
        form = DisbursementForm(drive=drive)

    return render(request, 'ledger/disbursement_form.html', {
        'drive': drive,
        'section': drive.section,
        'form': form,
        'available_balance': drive.available_balance,
        'is_edit': False,
    })


@login_required
@treasurer_required
def disbursement_update(request, disbursement_id):
    disbursement = get_object_or_404(
        # Never pull the receipt image bytes just to render the edit form.
        Disbursement.objects.select_related('drive', 'drive__section', 'category').defer('receipt_image_data'),
        disbursement_id=disbursement_id,
    )
    if disbursement.drive.section.treasurer_id != request.user.user_id:
        return render(request, '403.html', {'required_role': 'Section Owner (Treasurer)'}, status=403)

    drive = disbursement.drive
    max_available = drive.available_balance + disbursement.amount_spent

    if request.method == 'POST':
        form = DisbursementForm(request.POST, request.FILES, instance=disbursement, drive=drive)
        if form.is_valid():
            amount = form.cleaned_data['amount_spent']
            receipt_tuple = form.cleaned_data.get('receipt_file')

            with transaction.atomic():
                locked_drive = CollectionDrive.objects.select_for_update().get(pk=drive.pk)
                other_disbursed = (
                    Disbursement.objects.filter(drive=locked_drive)
                    .exclude(pk=disbursement.pk)
                    .aggregate(total=Coalesce(Sum('amount_spent'), Value(ZERO)))['total']
                )
                available = locked_drive.total_collected - other_disbursed
                if amount > available:
                    messages.error(
                        request,
                        f'Insufficient drive funds (BR-13): maximum available for this expense is PHP {available:.2f}.',
                    )
                    return redirect('ledger:disbursement_update', disbursement_id=disbursement.disbursement_id)

                updated = form.save(commit=False)
                if receipt_tuple:
                    filename, content_type, raw_bytes = receipt_tuple
                    updated.receipt_image = filename
                    updated.receipt_content_type = content_type
                    updated.receipt_image_data = raw_bytes
                updated.save()

            messages.success(request, f'Disbursement "{updated.title}" updated successfully.')
            return redirect('ledger:drive_detail', drive_id=drive.drive_id)
        messages.error(request, 'Could not update disbursement. Please fix the highlighted errors.')
    else:
        form = DisbursementForm(instance=disbursement, drive=drive)

    return render(request, 'ledger/disbursement_form.html', {
        'drive': drive,
        'section': drive.section,
        'disbursement': disbursement,
        'form': form,
        'available_balance': max_available,
        'is_edit': True,
    })


@login_required
@treasurer_required
def disbursement_delete(request, disbursement_id):
    disbursement = get_object_or_404(
        Disbursement.objects.select_related('drive', 'drive__section', 'category').defer('receipt_image_data'),
        disbursement_id=disbursement_id,
    )
    if disbursement.drive.section.treasurer_id != request.user.user_id:
        return render(request, '403.html', {'required_role': 'Section Owner (Treasurer)'}, status=403)

    if request.method == 'POST':
        title = disbursement.title
        drive_id = disbursement.drive_id
        with transaction.atomic():
            disbursement.delete()
        messages.success(request, f'Disbursement "{title}" deleted and drive cash balance updated.')
        return redirect('ledger:drive_detail', drive_id=drive_id)

    return render(request, 'ledger/disbursement_confirm_delete.html', {
        'drive': disbursement.drive,
        'section': disbursement.drive.section,
        'disbursement': disbursement,
    })


@login_required
def disbursement_receipt_image(request, disbursement_id):
    """
    Serves the persisted receipt PNG/JPEG from PostgreSQL (F-08).
    Strictly authorized: accessible ONLY to the section's owning Treasurer
    or an enrolled Member of that section (HTTP 403 otherwise).
    """
    disbursement = get_object_or_404(
        Disbursement.objects.select_related('drive', 'drive__section'),
        disbursement_id=disbursement_id,
    )
    section = disbursement.drive.section
    is_owner = request.user.is_treasurer and section.treasurer_id == request.user.user_id
    is_enrolled_member = (
        request.user.is_member
        and SectionMember.objects.filter(section=section, user=request.user).exists()
    )
    if not (is_owner or is_enrolled_member):
        return render(request, '403.html', {'required_role': 'Authorized Section Treasurer or Enrolled Member'}, status=403)

    response = HttpResponse(bytes(disbursement.receipt_image_data), content_type=disbursement.receipt_content_type)
    response['Content-Disposition'] = f'inline; filename="{disbursement.receipt_image}"'
    response['X-Content-Type-Options'] = 'nosniff'
    response['Cache-Control'] = 'private, max-age=3600'
    return response


@login_required
@treasurer_required
def category_list_create(request):
    """Lists all expense categories and allows Treasurers to add new ones (BR-15)."""
    if request.method == 'POST':
        form = ExpenseCategoryForm(request.POST)
        if form.is_valid():
            with transaction.atomic():
                cat = form.save()
            messages.success(request, f'Expense category "{cat.name}" added.')
            return redirect('ledger:category_list')
        messages.error(request, 'Could not add expense category. Please review the errors below.')
    else:
        form = ExpenseCategoryForm()

    categories = get_expense_categories()
    return render(request, 'ledger/category_list.html', {
        'categories': categories,
        'form': form,
    })


# ---------------------------------------------------------------------------
# TREASURER: FINANCIAL LEDGER SUMMARY & CSV EXPORT (F-10)
# ---------------------------------------------------------------------------

@login_required
@treasurer_required
def section_financial_report(request, section_id):
    section, forbidden = _get_owned_section_or_403(request, section_id)
    if forbidden:
        return forbidden

    report = get_section_financial_report(section)
    return render(request, 'ledger/section_report.html', report)


@login_required
@treasurer_required
def section_financial_report_csv(request, section_id):
    section, forbidden = _get_owned_section_or_403(request, section_id)
    if forbidden:
        return forbidden

    report = get_section_financial_report(section)
    safe_slug = re.sub(r'[^A-Za-z0-9_-]+', '_', section.section_name).strip('_') or 'Section'

    response = HttpResponse(content_type='text/csv; charset=utf-8')
    response['Content-Disposition'] = f'attachment; filename="AmbagLedger_{safe_slug}_Ledger_Report.csv"'

    writer = csv.writer(response)
    writer.writerow(['AMBAGLEDGER SEMESTER FINANCIAL LEDGER REPORT'])
    writer.writerow(['Section', sanitize_csv_cell(section.section_name)])
    writer.writerow(['Academic Term', sanitize_csv_cell(section.academic_term)])
    writer.writerow(['Treasurer', sanitize_csv_cell(section.treasurer.full_name)])
    writer.writerow([])

    writer.writerow(['SECTION TOTALS (PHP)'])
    writer.writerow(['Expected Total', 'Total Collected', 'Outstanding Arrears', 'Total Disbursed', 'Net Cash on Hand'])
    writer.writerow([
        f'{report["grand_expected"]:.2f}',
        f'{report["grand_collected"]:.2f}',
        f'{report["grand_arrears"]:.2f}',
        f'{report["grand_disbursed"]:.2f}',
        f'{report["grand_available"]:.2f}',
    ])
    writer.writerow([])

    writer.writerow(['COLLECTION DRIVES SUMMARY'])
    writer.writerow(['Drive Title', 'Status', 'Deadline', 'Target/Student (PHP)', 'Collected (PHP)', 'Arrears (PHP)', 'Disbursed (PHP)', 'Available Cash (PHP)'])
    for item in report['drives']:
        d = item['drive']
        writer.writerow([
            sanitize_csv_cell(d.title),
            d.status,
            d.deadline.isoformat(),
            f'{d.target_amount:.2f}',
            f'{item["total_collected"]:.2f}',
            f'{item["total_arrears"]:.2f}',
            f'{item["total_disbursed"]:.2f}',
            f'{item["available_balance"]:.2f}',
        ])
    writer.writerow([])

    writer.writerow(['STUDENT ARREARS LEDGER'])
    writer.writerow(['Student Name', 'Student ID', 'Roster Status', 'Total Expected (PHP)', 'Total Paid (PHP)', 'Outstanding Arrears (PHP)'])
    for s in report['student_summaries']:
        m = s['membership']
        writer.writerow([
            sanitize_csv_cell(m.user.full_name),
            sanitize_csv_cell(m.student_id_number),
            'ACTIVE' if m.is_active else 'REMOVED',
            f'{s["expected"]:.2f}',
            f'{s["paid"]:.2f}',
            f'{s["arrears"]:.2f}',
        ])
    writer.writerow([])

    writer.writerow(['OUTWARD DISBURSEMENTS & RECEIPT AUDIT LOG'])
    writer.writerow(['Date', 'Drive', 'Category', 'Title', 'Vendor', 'Amount Spent (PHP)', 'Receipt File', 'Notes'])
    for disb in report['all_disbursements']:
        writer.writerow([
            disb.disbursement_date.isoformat(),
            sanitize_csv_cell(disb.drive.title),
            sanitize_csv_cell(disb.category.name),
            sanitize_csv_cell(disb.title),
            sanitize_csv_cell(disb.vendor_name),
            f'{disb.amount_spent:.2f}',
            sanitize_csv_cell(disb.receipt_image),
            sanitize_csv_cell(disb.notes or ''),
        ])

    return response


# ---------------------------------------------------------------------------
# MEMBER: PUBLIC TRANSPARENCY DASHBOARD & PERSONAL PAYMENT HISTORY (F-09)
# ---------------------------------------------------------------------------

@login_required
@member_required
def member_drive_detail(request, drive_id):
    drive = get_object_or_404(
        CollectionDrive.objects.select_related('section', 'section__treasurer'),
        drive_id=drive_id,
    )
    # The roster is needed for the summary anyway; use it for the enrollment check too.
    memberships = get_section_memberships(drive.section_id)
    membership = next((m for m in memberships if m.user_id == request.user.user_id), None)
    if not membership:
        return render(request, '403.html', {'required_role': 'Enrolled Class Member'}, status=403)

    payments = list(Payment.objects.filter(drive=drive))
    all_disbursements = list(get_drive_disbursements_qs(drive=drive))
    summary = get_drive_financial_summary(
        drive, memberships=memberships, payments=payments, disbursements=all_disbursements,
    )

    # Personal standing for logged-in member
    personal_row = next(
        (r for r in summary['roster_rows'] if r['membership'].membership_id == membership.membership_id),
        {
            'membership': membership,
            'paid': ZERO,
            'remaining': drive.target_amount,
            'payment_status': 'PENDING',
            'progress_pct': 0,
        },
    )

    # Filter roster by payment status
    roster_filter = request.GET.get('payment_status', '').strip().upper()
    if roster_filter in ('PAID', 'PARTIAL', 'PENDING'):
        filtered_roster = [r for r in summary['roster_rows'] if r['payment_status'] == roster_filter]
    else:
        roster_filter = ''
        filtered_roster = summary['roster_rows']

    # Filter disbursements by category
    category_filter = request.GET.get('category', '').strip()
    selected_category_id = None
    disbursements = all_disbursements
    if category_filter.isdigit():
        selected_category_id = int(category_filter)
        disbursements = [d for d in all_disbursements if d.category_id == selected_category_id]

    my_payments = [p for p in payments if p.membership_id == membership.membership_id]
    categories = get_expense_categories()

    return render(request, 'ledger/member_drive_detail.html', {
        'drive': drive,
        'section': drive.section,
        'membership': membership,
        'personal_row': personal_row,
        'summary': summary,
        'roster_rows': filtered_roster,
        'roster_filter': roster_filter,
        'my_payments': my_payments,
        'disbursements': disbursements,
        'categories': categories,
        'selected_category_id': selected_category_id,
    })


@login_required
@member_required
def member_payment_history(request):
    """COULD HAVE: Student Personal Payment History View across all enrolled sections & drives."""
    payments = list(
        Payment.objects.filter(membership__user=request.user)
        .select_related('drive', 'drive__section', 'membership')
        .order_by('-payment_date', '-payment_id')
    )
    total_valid_paid = sum(
        (p.amount_paid for p in payments if p.is_valid),
        ZERO,
    )
    valid_count = sum(1 for p in payments if p.is_valid)
    void_count = sum(1 for p in payments if not p.is_valid)

    return render(request, 'ledger/member_payment_history.html', {
        'payments': payments,
        'total_valid_paid': total_valid_paid,
        'valid_count': valid_count,
        'void_count': void_count,
    })
