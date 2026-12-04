from collections import defaultdict
from decimal import Decimal

from django.core.cache import cache
from django.db.models import DecimalField, OuterRef, Subquery, Sum, Value
from django.db.models.functions import Coalesce

from sections.models import SectionMember
from .models import CollectionDrive, Disbursement, ExpenseCategory, Payment

ZERO = Decimal('0.00')
_MONEY_FIELD = DecimalField(max_digits=12, decimal_places=2)

EXPENSE_CATEGORIES_CACHE_KEY = 'ledger:expense_categories:v1'
EXPENSE_CATEGORIES_CACHE_TTL = 300  # seconds


def sanitize_csv_cell(value):
    """Neutralize spreadsheet formula injection in CSV exports."""
    text = '' if value is None else str(value)
    if text and text[0] in ('=', '+', '-', '@', '\t', '\r'):
        return "'" + text
    return text


# ---------------------------------------------------------------------------
# Internal helpers (pure Python, no database access)
# ---------------------------------------------------------------------------

def get_drive_disbursements_qs(**filters):
    """Disbursement rows for list/summary use. Never loads the receipt image bytes."""
    return (
        Disbursement.objects.filter(**filters)
        .select_related('category')
        .defer('receipt_image_data')
    )


def _category_breakdown(disbursements, total_disbursed):
    """Group disbursements by expense category, ordered by largest spend first."""
    grouped = {}
    for d in disbursements:
        row = grouped.get(d.category_id)
        if row is None:
            row = grouped[d.category_id] = {
                'category__category_id': d.category_id,
                'category__name': d.category.name,
                'total_spent': ZERO,
            }
        row['total_spent'] += d.amount_spent

    rows = sorted(grouped.values(), key=lambda r: (-r['total_spent'], r['category__name']))
    for row in rows:
        row['share_pct'] = (
            round(float(row['total_spent'] / total_disbursed) * 100, 1)
            if total_disbursed > ZERO
            else 0.0
        )
    return rows


def _summarize_drive(drive, memberships, paid_by_membership, disbursements):
    """
    Builds the per-drive financial summary from data that has already been fetched:
    memberships (with user), {membership_id: valid total paid}, and the drive's disbursements.
    """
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
    total_disbursed = sum((d.amount_spent for d in disbursements), ZERO)
    available_balance = total_collected - total_disbursed
    expected_total = drive.target_amount * active_count
    collection_pct = (
        min(round(float(total_collected / expected_total) * 100, 1), 100.0)
        if expected_total > ZERO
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
        # Categorized disbursement breakdown (COULD HAVE)
        'category_breakdown': _category_breakdown(disbursements, total_disbursed),
    }


# ---------------------------------------------------------------------------
# Public service functions
# ---------------------------------------------------------------------------

def get_expense_categories():
    """
    All expense categories ordered by name, cached in-process for a few minutes.
    Categories change rarely; ledger.signals clears the cache on any save/delete.
    """
    categories = cache.get(EXPENSE_CATEGORIES_CACHE_KEY)
    if categories is None:
        categories = list(ExpenseCategory.objects.order_by('name'))
        cache.set(EXPENSE_CATEGORIES_CACHE_KEY, categories, EXPENSE_CATEGORIES_CACHE_TTL)
    return categories


def invalidate_expense_categories_cache():
    cache.delete(EXPENSE_CATEGORIES_CACHE_KEY)

def get_section_memberships(section):
    """Full section roster (active first, then by name) with users joined."""
    return list(
        SectionMember.objects.filter(section=section)
        .select_related('user')
        .order_by('-is_active', 'user__full_name')
    )


def get_drive_financial_summary(drive, memberships=None, payments=None, disbursements=None):
    """
    Computes complete financial metrics, per-student payment standing (Paid/Partial/Pending),
    and categorized disbursement breakdown for a single CollectionDrive without N+1 queries.

    Callers that already fetched the drive's payments (any status) and/or disbursements
    (with ``category`` selected) can pass them in to skip the corresponding queries.
    """
    if memberships is None:
        memberships = get_section_memberships(drive.section_id)

    if payments is None:
        paid_by_membership = {
            row['membership_id']: row['total_paid']
            for row in Payment.objects.filter(drive=drive, status=Payment.Status.VALID)
            .order_by()
            .values('membership_id')
            .annotate(total_paid=Coalesce(Sum('amount_paid'), Value(ZERO)))
        }
    else:
        paid_by_membership = defaultdict(lambda: ZERO)
        for p in payments:
            if p.status == Payment.Status.VALID:
                paid_by_membership[p.membership_id] += p.amount_paid
        paid_by_membership = dict(paid_by_membership)

    if disbursements is None:
        disbursements = list(get_drive_disbursements_qs(drive=drive))

    return _summarize_drive(drive, memberships, paid_by_membership, disbursements)


def annotate_drive_totals(queryset):
    """
    Annotates a CollectionDrive queryset with ``annotated_collected`` (valid payments)
    and ``annotated_disbursed`` in the same query. Correlated subqueries avoid the JOIN
    multiplication you get from summing two reverse relations at once.
    """
    collected_sq = (
        Payment.objects.filter(drive=OuterRef('pk'), status=Payment.Status.VALID)
        .order_by()
        .values('drive')
        .annotate(total=Sum('amount_paid'))
        .values('total')
    )
    disbursed_sq = (
        Disbursement.objects.filter(drive=OuterRef('pk'))
        .order_by()
        .values('drive')
        .annotate(total=Sum('amount_spent'))
        .values('total')
    )
    return queryset.annotate(
        annotated_collected=Coalesce(
            Subquery(collected_sq, output_field=_MONEY_FIELD), Value(ZERO), output_field=_MONEY_FIELD,
        ),
        annotated_disbursed=Coalesce(
            Subquery(disbursed_sq, output_field=_MONEY_FIELD), Value(ZERO), output_field=_MONEY_FIELD,
        ),
    )


def get_annotated_section_drives(section, status_filter='', active_count=None):
    """
    Returns a section's CollectionDrives with collected/disbursed totals in ONE query.
    Pass ``active_count`` when the caller already knows it to skip the COUNT query.
    """
    qs = annotate_drive_totals(
        CollectionDrive.objects.filter(section=section).select_related('section')
    )
    if status_filter in (CollectionDrive.Status.ACTIVE, CollectionDrive.Status.CLOSED):
        qs = qs.filter(status=status_filter)

    drives = list(qs)
    if active_count is None:
        active_count = section.memberships.filter(is_active=True).count()

    for d in drives:
        d.calc_collected = d.annotated_collected or ZERO
        d.calc_disbursed = d.annotated_disbursed or ZERO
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

    Runs a fixed number of queries no matter how many drives the section has:
    roster, drives, grouped valid payments, and disbursements (receipt bytes deferred).
    """
    memberships = get_section_memberships(section)
    drives = list(CollectionDrive.objects.filter(section=section).order_by('-created_at'))

    paid_by_drive = defaultdict(dict)
    for row in (
        Payment.objects.filter(drive__section=section, status=Payment.Status.VALID)
        .order_by()
        .values('drive_id', 'membership_id')
        .annotate(total_paid=Coalesce(Sum('amount_paid'), Value(ZERO)))
    ):
        paid_by_drive[row['drive_id']][row['membership_id']] = row['total_paid']

    all_disbursements = list(
        Disbursement.objects.filter(drive__section=section)
        .select_related('drive', 'category')
        .defer('receipt_image_data')
        .order_by('-disbursement_date', '-created_at')
    )
    disbursements_by_drive = defaultdict(list)
    for d in all_disbursements:
        disbursements_by_drive[d.drive_id].append(d)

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
        summary = _summarize_drive(
            drive,
            memberships,
            paid_by_drive.get(drive.drive_id, {}),
            disbursements_by_drive.get(drive.drive_id, []),
        )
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

    return {
        'section': section,
        'drives': drive_summaries,
        'student_summaries': list(student_totals.values()),
        'category_breakdown': _category_breakdown(all_disbursements, grand_disbursed),
        'all_disbursements': all_disbursements,
        'grand_expected': grand_expected,
        'grand_collected': grand_collected,
        'grand_arrears': grand_arrears,
        'grand_disbursed': grand_disbursed,
        'grand_available': grand_available,
        'grand_collection_pct': grand_collection_pct,
    }
