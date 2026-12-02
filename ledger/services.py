from decimal import Decimal
from django.db.models import Q, Sum, Value
from django.db.models.functions import Coalesce

from sections.models import SectionMember
from .models import CollectionDrive, Disbursement, Payment

ZERO = Decimal('0.00')


def sanitize_csv_cell(value):
    """Neutralize spreadsheet formula injection in CSV exports."""
    text = '' if value is None else str(value)
    if text and text[0] in ('=', '+', '-', '@', '\t', '\r'):
        return "'" + text
    return text


def get_drive_financial_summary(drive, memberships=None):
    """
    Computes complete financial metrics, per-student payment standing (Paid/Partial/Pending),
    and categorized disbursement breakdown for a single CollectionDrive without N+1 queries.
    """
    if memberships is None:
        memberships = list(
            SectionMember.objects.filter(section=drive.section)
            .select_related('user')
            .order_by('-is_active', 'user__full_name')
        )

    # Aggregate valid payments per membership_id in a single query
    valid_totals_qs = (
        Payment.objects.filter(drive=drive, status=Payment.Status.VALID)
        .values('membership_id')
        .annotate(total_paid=Coalesce(Sum('amount_paid'), Value(ZERO)))
    )
    paid_by_membership = {row['membership_id']: row['total_paid'] for row in valid_totals_qs}

    roster_rows = []
    paid_count = 0
    partial_count = 0
    pending_count = 0
    active_count = 0
    total_arrears = ZERO

    for membership in memberships:
        paid = paid_by_membership.get(membership.membership_id, ZERO)
        remaining = max(drive.target_amount - paid, ZERO)
        if paid >= drive.target_amount:
            payment_status = 'PAID'
        elif paid > ZERO:
            payment_status = 'PARTIAL'
        else:
            payment_status = 'PENDING'

        if membership.is_active:
            active_count += 1
            total_arrears += remaining
            if payment_status == 'PAID':
                paid_count += 1
            elif payment_status == 'PARTIAL':
                partial_count += 1
            else:
                pending_count += 1

        # Include active students, plus any inactive student who already has valid payments recorded
        if membership.is_active or paid > ZERO:
            roster_rows.append({
                'membership': membership,
                'paid': paid,
                'remaining': remaining,
                'payment_status': payment_status,
                'progress_pct': min(int((paid / drive.target_amount) * 100), 100) if drive.target_amount > ZERO else 0,
            })

    total_collected = sum(paid_by_membership.values(), ZERO)
    total_disbursed = (
        Disbursement.objects.filter(drive=drive)
        .aggregate(total=Coalesce(Sum('amount_spent'), Value(ZERO)))['total']
    )
    available_balance = total_collected - total_disbursed
    expected_total = drive.target_amount * active_count
    collection_pct = (
        min(round(float(total_collected / expected_total) * 100, 1), 100.0)
        if expected_total > ZERO
        else 0.0
    )

    # Categorized disbursement breakdown (COULD HAVE)
    category_rows = list(
        Disbursement.objects.filter(drive=drive)
        .values('category__category_id', 'category__name')
        .annotate(total_spent=Coalesce(Sum('amount_spent'), Value(ZERO)))
        .order_by('-total_spent', 'category__name')
    )
    for row in category_rows:
        row['share_pct'] = (
            round(float(row['total_spent'] / total_disbursed) * 100, 1)
            if total_disbursed > ZERO
            else 0.0
        )

    return {
        'roster_rows': roster_rows,
        'active_count': active_count,
        'paid_count': paid_count,
        'partial_count': partial_count,
        'pending_count': pending_count,
        'expected_total': expected_total,
        'total_collected': total_collected,
        'total_arrears': total_arrears,
        'total_disbursed': total_disbursed,
        'available_balance': available_balance,
        'collection_pct': collection_pct,
        'category_breakdown': category_rows,
    }


def get_annotated_section_drives(section, status_filter=''):
    """Returns CollectionDrive queryset for a section with collected/disbursed annotations (no N+1)."""
    qs = (
        CollectionDrive.objects.filter(section=section)
        .select_related('section')
        .annotate(
            annotated_collected=Coalesce(
                Sum('payments__amount_paid', filter=Q(payments__status=Payment.Status.VALID)),
                Value(ZERO),
            ),
        )
    )
    if status_filter in (CollectionDrive.Status.ACTIVE, CollectionDrive.Status.CLOSED):
        qs = qs.filter(status=status_filter)

    drives = list(qs)
    # Fetch disbursements sum per drive in a single grouped query (avoids JOIN multiplication!)
    disb_map = {
        row['drive_id']: row['total']
        for row in Disbursement.objects.filter(drive__section=section)
        .values('drive_id')
        .annotate(total=Coalesce(Sum('amount_spent'), Value(ZERO)))
    }
    active_count = section.memberships.filter(is_active=True).count()
    for d in drives:
        d.calc_collected = d.annotated_collected or ZERO
        d.calc_disbursed = disb_map.get(d.drive_id, ZERO)
        d.calc_available = d.calc_collected - d.calc_disbursed
        d.calc_expected = d.target_amount * active_count
        d.calc_pct = (
            min(round(float(d.calc_collected / d.calc_expected) * 100, 1), 100.0)
            if d.calc_expected > ZERO
            else 0.0
        )
    return drives, active_count


def get_section_financial_report(section):
    """
    Compiles multi-table semester ledger summary across all drives in a section (F-10).
    """
    memberships = list(
        SectionMember.objects.filter(section=section)
        .select_related('user')
        .order_by('-is_active', 'user__full_name')
    )
    drives = list(CollectionDrive.objects.filter(section=section).order_by('-created_at'))

    drive_summaries = []
    grand_expected = ZERO
    grand_collected = ZERO
    grand_arrears = ZERO
    grand_disbursed = ZERO

    student_totals = {
        m.membership_id: {
            'membership': m,
            'expected': ZERO,
            'paid': ZERO,
            'arrears': ZERO,
        }
        for m in memberships
    }

    for drive in drives:
        summary = get_drive_financial_summary(drive, memberships=memberships)
        drive_summaries.append({
            'drive': drive,
            **summary,
        })
        grand_expected += summary['expected_total']
        grand_collected += summary['total_collected']
        grand_arrears += summary['total_arrears']
        grand_disbursed += summary['total_disbursed']

        for row in summary['roster_rows']:
            mid = row['membership'].membership_id
            if mid in student_totals:
                if row['membership'].is_active:
                    student_totals[mid]['expected'] += drive.target_amount
                    student_totals[mid]['arrears'] += row['remaining']
                student_totals[mid]['paid'] += row['paid']

    grand_available = grand_collected - grand_disbursed
    grand_collection_pct = (
        min(round(float(grand_collected / grand_expected) * 100, 1), 100.0)
        if grand_expected > ZERO
        else 0.0
    )

    category_breakdown = list(
        Disbursement.objects.filter(drive__section=section)
        .values('category__name')
        .annotate(total_spent=Coalesce(Sum('amount_spent'), Value(ZERO)))
        .order_by('-total_spent', 'category__name')
    )
    for row in category_breakdown:
        row['share_pct'] = (
            round(float(row['total_spent'] / grand_disbursed) * 100, 1)
            if grand_disbursed > ZERO
            else 0.0
        )

    all_disbursements = list(
        Disbursement.objects.filter(drive__section=section)
        .select_related('drive', 'category')
        .order_by('-disbursement_date', '-created_at')
    )

    return {
        'section': section,
        'drives': drive_summaries,
        'student_summaries': list(student_totals.values()),
        'category_breakdown': category_breakdown,
        'all_disbursements': all_disbursements,
        'grand_expected': grand_expected,
        'grand_collected': grand_collected,
        'grand_arrears': grand_arrears,
        'grand_disbursed': grand_disbursed,
        'grand_available': grand_available,
        'grand_collection_pct': grand_collection_pct,
    }
