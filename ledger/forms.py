import os
import re
from decimal import Decimal
from django import forms
from django.db.models import Sum, Value
from django.db.models.functions import Coalesce

from sections.models import SectionMember
from .models import CollectionDrive, Disbursement, ExpenseCategory, Payment

ZERO = Decimal('0.00')
MAX_RECEIPT_BYTES = 5 * 1024 * 1024  # 5 MB
PNG_MAGIC = b'\x89PNG\r\n\x1a\n'
JPEG_MAGIC = b'\xff\xd8\xff'


def validate_receipt_upload(uploaded_file):
    """
    Validates BR-14: receipt must be a genuine PNG or JPEG image (extension + magic bytes + size).
    Returns (sanitized_filename, content_type, raw_bytes).
    """
    if not uploaded_file:
        raise forms.ValidationError('A photographic receipt image (PNG or JPEG) is required (BR-14).')

    if uploaded_file.size == 0:
        raise forms.ValidationError('The uploaded receipt file is empty.')

    if uploaded_file.size > MAX_RECEIPT_BYTES:
        raise forms.ValidationError('Receipt image must not exceed 5 MB.')

    original_name = os.path.basename(uploaded_file.name or '').strip()
    ext = os.path.splitext(original_name)[1].lower()
    if ext not in ('.png', '.jpg', '.jpeg'):
        raise forms.ValidationError('Receipt image must be in PNG (.png) or JPEG (.jpg, .jpeg) format (BR-14).')

    raw_bytes = uploaded_file.read()
    uploaded_file.seek(0)

    if raw_bytes.startswith(PNG_MAGIC) and ext == '.png':
        content_type = 'image/png'
    elif raw_bytes.startswith(JPEG_MAGIC) and ext in ('.jpg', '.jpeg'):
        content_type = 'image/jpeg'
    else:
        raise forms.ValidationError(
            'Invalid image file content. Upload a genuine PNG or JPEG photograph matching its file extension (BR-14).'
        )

    safe_base = re.sub(r'[^A-Za-z0-9._-]+', '_', original_name)[:200]
    if not safe_base:
        safe_base = 'receipt' + ext

    return safe_base, content_type, raw_bytes


class CollectionDriveForm(forms.ModelForm):
    class Meta:
        model = CollectionDrive
        fields = ['title', 'purpose', 'target_amount', 'deadline', 'status']
        labels = {
            'title': 'Collection Drive Title',
            'purpose': 'Purpose / Description',
            'target_amount': 'Per-Student Target Amount (PHP)',
            'deadline': 'Collection Deadline',
            'status': 'Drive Status',
        }
        widgets = {
            'title': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'e.g., Laboratory Manual Printing Fund',
                'maxlength': '150',
            }),
            'purpose': forms.Textarea(attrs={
                'class': 'form-control',
                'rows': 3,
                'placeholder': 'Describe what the collected funds will be used for...',
            }),
            'target_amount': forms.NumberInput(attrs={
                'class': 'form-control',
                'step': '0.01',
                'min': '0.01',
                'placeholder': 'e.g., 150.00',
            }),
            'deadline': forms.DateInput(attrs={
                'class': 'form-control',
                'type': 'date',
            }),
            'status': forms.Select(attrs={'class': 'form-control'}),
        }
        help_texts = {
            'target_amount': 'Mandatory contribution amount per student in Philippine Pesos (must be > 0).',
            'status': 'ACTIVE drives accept cash payments; CLOSED drives are finalized for auditing.',
        }

    def __init__(self, *args, section=None, **kwargs):
        self.section = section
        super().__init__(*args, **kwargs)
        if not self.instance.pk:
            # Default new drives to ACTIVE
            self.fields['status'].initial = CollectionDrive.Status.ACTIVE

    def clean_title(self):
        value = (self.cleaned_data.get('title') or '').strip()
        if not value:
            raise forms.ValidationError('Collection drive title cannot be blank.')
        if len(value) < 2:
            raise forms.ValidationError('Collection drive title must be at least 2 characters long.')
        return value

    def clean_target_amount(self):
        amount = self.cleaned_data.get('target_amount')
        if amount is None or amount <= ZERO:
            raise forms.ValidationError('Target contribution per student must be greater than PHP 0.00 (BR-06).')
        if amount > Decimal('9999999.99'):
            raise forms.ValidationError('Target amount exceeds allowed maximum.')

        # On edit, ensure target_amount does not drop below any student's already-logged valid payments (BR-09)
        if self.instance.pk:
            highest_paid = (
                Payment.objects.filter(drive=self.instance, status=Payment.Status.VALID)
                .values('membership_id')
                .annotate(total=Coalesce(Sum('amount_paid'), Value(ZERO)))
                .order_by('-total')
                .first()
            )
            if highest_paid and amount < highest_paid['total']:
                raise forms.ValidationError(
                    f'Target amount cannot be lower than PHP {highest_paid["total"]:.2f}, '
                    f'which has already been paid by a rostered student (BR-09).'
                )
        return amount


class PaymentForm(forms.Form):
    """
    Logs a physical cash payment installment for a rostered student (F-05).
    Enforces BR-08 (amount > 0) and BR-09 (no overpayment beyond target_amount).
    """

    membership = forms.ModelChoiceField(
        queryset=SectionMember.objects.none(),
        label='Enrolled Student',
        widget=forms.Select(attrs={'class': 'form-control'}),
        empty_label='-- Select an active rostered student --',
    )
    amount_paid = forms.DecimalField(
        max_digits=10,
        decimal_places=2,
        label='Cash Amount Received (PHP)',
        widget=forms.NumberInput(attrs={
            'class': 'form-control',
            'step': '0.01',
            'min': '0.01',
            'placeholder': 'e.g., 50.00',
        }),
        help_text='Partial installments are supported; remaining balance is deducted automatically.',
    )
    notes = forms.CharField(
        required=False,
        label='Remarks / Notes (Optional)',
        widget=forms.Textarea(attrs={
            'class': 'form-control',
            'rows': 2,
            'placeholder': 'e.g., Paid 1st installment during lab session',
        }),
    )

    def __init__(self, *args, drive=None, **kwargs):
        self.drive = drive
        super().__init__(*args, **kwargs)
        if drive is not None:
            paid_map = {
                row['membership_id']: row['total']
                for row in Payment.objects.filter(drive=drive, status=Payment.Status.VALID)
                .values('membership_id')
                .annotate(total=Coalesce(Sum('amount_paid'), Value(ZERO)))
            }
            self.paid_map = paid_map
            qs = (
                SectionMember.objects.filter(section=drive.section, is_active=True)
                .select_related('user')
                .order_by('user__full_name')
            )
            self.fields['membership'].queryset = qs
            self.fields['membership'].label_from_instance = (
                lambda m: (
                    f"{m.user.full_name} ({m.student_id_number}) — "
                    f"Balance: PHP {max(drive.target_amount - paid_map.get(m.membership_id, ZERO), ZERO):.2f}"
                )
            )
        else:
            self.paid_map = {}

    def clean_amount_paid(self):
        amount = self.cleaned_data.get('amount_paid')
        if amount is None or amount <= ZERO:
            raise forms.ValidationError('Cash payment amount must be greater than PHP 0.00 (BR-08).')
        return amount

    def clean(self):
        cleaned_data = super().clean()
        membership = cleaned_data.get('membership')
        amount = cleaned_data.get('amount_paid')

        if not self.drive:
            return cleaned_data

        if not self.drive.is_active:
            raise forms.ValidationError('Cannot log new payments because this collection drive is CLOSED.')

        if membership and amount:
            already_paid = (
                Payment.objects.filter(
                    drive=self.drive,
                    membership=membership,
                    status=Payment.Status.VALID,
                ).aggregate(total=Coalesce(Sum('amount_paid'), Value(ZERO)))['total']
            )
            remaining = self.drive.target_amount - already_paid
            if remaining <= ZERO:
                raise forms.ValidationError(
                    f'{membership.user.full_name} has already paid the full target of '
                    f'PHP {self.drive.target_amount:.2f} (BR-09).'
                )
            if already_paid + amount > self.drive.target_amount:
                raise forms.ValidationError(
                    f'Overpayment blocked (BR-09): {membership.user.full_name} has already paid '
                    f'PHP {already_paid:.2f}. Maximum remaining balance is PHP {remaining:.2f}.'
                )

        return cleaned_data


class PaymentEditForm(forms.ModelForm):
    """Allows Treasurer to correct a VALID payment entry while enforcing BR-08, BR-09, and BR-13 (F-06)."""

    class Meta:
        model = Payment
        fields = ['amount_paid', 'notes']
        labels = {
            'amount_paid': 'Corrected Cash Amount (PHP)',
            'notes': 'Correction Reason / Notes',
        }
        widgets = {
            'amount_paid': forms.NumberInput(attrs={
                'class': 'form-control',
                'step': '0.01',
                'min': '0.01',
            }),
            'notes': forms.Textarea(attrs={
                'class': 'form-control',
                'rows': 3,
                'placeholder': 'Explain the correction made for audit transparency...',
            }),
        }

    def clean_amount_paid(self):
        amount = self.cleaned_data.get('amount_paid')
        if amount is None or amount <= ZERO:
            raise forms.ValidationError('Payment amount must be greater than PHP 0.00 (BR-08).')
        return amount

    def clean(self):
        cleaned_data = super().clean()
        new_amount = cleaned_data.get('amount_paid')
        payment = self.instance
        if not payment or not payment.pk or new_amount is None:
            return cleaned_data

        if not payment.is_valid:
            raise forms.ValidationError('Voided payment records are immutable and cannot be edited (BR-11).')

        drive = payment.drive
        other_paid = (
            Payment.objects.filter(
                drive=drive,
                membership=payment.membership,
                status=Payment.Status.VALID,
            )
            .exclude(pk=payment.pk)
            .aggregate(total=Coalesce(Sum('amount_paid'), Value(ZERO)))['total']
        )
        if other_paid + new_amount > drive.target_amount:
            max_allowed = max(drive.target_amount - other_paid, ZERO)
            raise forms.ValidationError(
                f'Overpayment blocked (BR-09): maximum allowable amount for this entry is PHP {max_allowed:.2f}.'
            )

        # Ensure reducing this payment does not cause negative available cash balance (BR-13)
        total_collected_other = (
            Payment.objects.filter(drive=drive, status=Payment.Status.VALID)
            .exclude(pk=payment.pk)
            .aggregate(total=Coalesce(Sum('amount_paid'), Value(ZERO)))['total']
        )
        total_disbursed = drive.total_disbursed
        if total_collected_other + new_amount < total_disbursed:
            raise forms.ValidationError(
                f'Cannot reduce payment to PHP {new_amount:.2f}: total collected would drop below '
                f'already disbursed expenses of PHP {total_disbursed:.2f} (BR-13).'
            )

        return cleaned_data


class PaymentVoidForm(forms.Form):
    """Requires an auditable reason when voiding a payment record (BR-11)."""

    notes = forms.CharField(
        required=True,
        min_length=4,
        max_length=500,
        label='Reason for Voiding Transaction',
        widget=forms.Textarea(attrs={
            'class': 'form-control',
            'rows': 3,
            'placeholder': 'e.g., Duplicate entry logged by mistake; actual cash received once.',
        }),
        help_text='This reason is permanently saved on the voided record for class audit transparency (BR-11).',
    )

    def clean_notes(self):
        value = (self.cleaned_data.get('notes') or '').strip()
        if len(value) < 4:
            raise forms.ValidationError('Please provide a clear void reason (at least 4 characters).')
        return value


class DisbursementForm(forms.ModelForm):
    """
    Logs or edits an outward disbursement with mandatory PNG/JPEG receipt proof (F-07 & F-08).
    Enforces BR-12 (> 0), BR-13 (<= available balance), BR-14 (PNG/JPEG), and BR-15 (category).
    """

    receipt_file = forms.FileField(
        required=True,
        label='Physical Receipt Photograph (PNG or JPEG)',
        widget=forms.ClearableFileInput(attrs={
            'class': 'form-control',
            'accept': 'image/png,image/jpeg,.png,.jpg,.jpeg',
        }),
        help_text='Upload a clear photo of the paper receipt (PNG or JPEG, max 5 MB) — required by BR-14.',
    )

    class Meta:
        model = Disbursement
        fields = ['category', 'title', 'vendor_name', 'amount_spent', 'disbursement_date', 'notes']
        labels = {
            'category': 'Expense Category',
            'title': 'Expense Title / Item Summary',
            'vendor_name': 'Merchant / Store / Vendor',
            'amount_spent': 'Amount Disbursed (PHP)',
            'disbursement_date': 'Date of Expense',
            'notes': 'Itemized Details / Notes (Optional)',
        }
        widgets = {
            'category': forms.Select(attrs={'class': 'form-control'}),
            'title': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'e.g., 45 Printed Lab Manuals',
                'maxlength': '150',
            }),
            'vendor_name': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'e.g., CIT-U Copy Center',
                'maxlength': '100',
            }),
            'amount_spent': forms.NumberInput(attrs={
                'class': 'form-control',
                'step': '0.01',
                'min': '0.01',
                'placeholder': 'e.g., 1250.00',
            }),
            'disbursement_date': forms.DateInput(attrs={
                'class': 'form-control',
                'type': 'date',
            }),
            'notes': forms.Textarea(attrs={
                'class': 'form-control',
                'rows': 3,
                'placeholder': 'List itemized quantities or receipt reference number...',
            }),
        }

    def __init__(self, *args, drive=None, **kwargs):
        self.drive = drive
        super().__init__(*args, **kwargs)
        self.fields['category'].queryset = ExpenseCategory.objects.all().order_by('name')
        self.fields['category'].empty_label = '-- Select an expense category --'
        if self.instance.pk:
            self.fields['receipt_file'].required = False
            self.fields['receipt_file'].help_text = (
                f'Current receipt: {self.instance.receipt_image}. Upload a new PNG/JPEG only if replacing it.'
            )

    def clean_title(self):
        value = (self.cleaned_data.get('title') or '').strip()
        if len(value) < 2:
            raise forms.ValidationError('Expense title must be at least 2 characters long.')
        return value

    def clean_vendor_name(self):
        value = (self.cleaned_data.get('vendor_name') or '').strip()
        if len(value) < 2:
            raise forms.ValidationError('Vendor name must be at least 2 characters long.')
        return value

    def clean_amount_spent(self):
        amount = self.cleaned_data.get('amount_spent')
        if amount is None or amount <= ZERO:
            raise forms.ValidationError('Disbursement amount must be greater than PHP 0.00 (BR-12).')
        return amount

    def clean_receipt_file(self):
        uploaded = self.cleaned_data.get('receipt_file')
        if not uploaded:
            # Check filename metadata instead of receipt_image_data so deferred
            # binary receipt bytes are not lazily loaded during edit validation.
            if self.instance.pk and self.instance.receipt_image:
                return None
            raise forms.ValidationError('A photographic receipt image (PNG or JPEG) is required (BR-14).')
        return validate_receipt_upload(uploaded)

    def clean(self):
        cleaned_data = super().clean()
        amount = cleaned_data.get('amount_spent')
        drive = self.drive or (self.instance.drive if self.instance.pk else None)

        if drive and amount is not None:
            total_collected = drive.total_collected
            other_disbursed_qs = Disbursement.objects.filter(drive=drive)
            if self.instance.pk:
                other_disbursed_qs = other_disbursed_qs.exclude(pk=self.instance.pk)
            other_disbursed = other_disbursed_qs.aggregate(
                total=Coalesce(Sum('amount_spent'), Value(ZERO))
            )['total']
            available = total_collected - other_disbursed
            if amount > available:
                raise forms.ValidationError(
                    f'Insufficient drive funds (BR-13): disbursement of PHP {amount:.2f} exceeds '
                    f'available cash balance of PHP {available:.2f} '
                    f'(Collected: PHP {total_collected:.2f}, Already Disbursed: PHP {other_disbursed:.2f}).'
                )

        return cleaned_data


class ExpenseCategoryForm(forms.ModelForm):
    class Meta:
        model = ExpenseCategory
        fields = ['name', 'description']
        labels = {
            'name': 'Category Name',
            'description': 'Description (Optional)',
        }
        widgets = {
            'name': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'e.g., Laboratory Supplies',
                'maxlength': '50',
            }),
            'description': forms.Textarea(attrs={
                'class': 'form-control',
                'rows': 2,
                'placeholder': 'Brief note on what expenses belong in this category...',
            }),
        }

    def clean_name(self):
        name = (self.cleaned_data.get('name') or '').strip()
        if len(name) < 2:
            raise forms.ValidationError('Category name must be at least 2 characters long.')
        qs = ExpenseCategory.objects.filter(name__iexact=name)
        if self.instance.pk:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise forms.ValidationError(f'An expense category named "{name}" already exists.')
        return name
