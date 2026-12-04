from decimal import Decimal
from django.core.exceptions import ValidationError
from django.core.validators import MinLengthValidator
from django.db import models
from django.db.models import Sum

from sections.models import Section, SectionMember


class CollectionDrive(models.Model):
    """
    Maps to 'collection_drives' in AmbagLedger Data Dictionary (Section 4.4).
    Enforces BR-06 (target_amount > 0), BR-07 (status IN ('ACTIVE', 'CLOSED')),
    and BR-16 (ON DELETE RESTRICT from section and linked transactions).
    """

    class Status(models.TextChoices):
        ACTIVE = 'ACTIVE', 'Active'
        CLOSED = 'CLOSED', 'Closed'

    drive_id = models.AutoField(primary_key=True)
    section = models.ForeignKey(
        Section,
        on_delete=models.RESTRICT,
        db_column='section_id',
        related_name='drives',
    )
    title = models.CharField(
        max_length=150,
        validators=[MinLengthValidator(2)],
    )
    purpose = models.TextField(blank=True, null=True)
    target_amount = models.DecimalField(max_digits=10, decimal_places=2)
    deadline = models.DateField()
    status = models.CharField(
        max_length=10,
        choices=Status.choices,
        default=Status.ACTIVE,
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'collection_drives'
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['section', 'status', 'deadline'], name='idx_drive_sec_status_due'),
        ]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(target_amount__gt=Decimal('0.00')),
                name='collection_drives_target_positive',
            ),
            models.CheckConstraint(
                condition=models.Q(status__in=['ACTIVE', 'CLOSED']),
                name='collection_drives_status_check',
            ),
            models.CheckConstraint(
                condition=~models.Q(title=''),
                name='collection_drives_title_not_empty',
            ),
        ]

    @property
    def total_collected(self):
        total = self.payments.filter(status=Payment.Status.VALID).aggregate(
            total=Sum('amount_paid')
        )['total']
        return total or Decimal('0.00')

    @property
    def total_disbursed(self):
        total = self.disbursements.aggregate(total=Sum('amount_spent'))['total']
        return total or Decimal('0.00')

    @property
    def available_balance(self):
        return self.total_collected - self.total_disbursed

    @property
    def is_active(self):
        return self.status == self.Status.ACTIVE

    def clean(self):
        super().clean()
        if self.title is not None:
            self.title = self.title.strip()
            if not self.title:
                raise ValidationError({'title': 'Collection drive title cannot be blank.'})
        if self.purpose is not None:
            self.purpose = self.purpose.strip() or None
        if self.target_amount is not None and self.target_amount <= Decimal('0.00'):
            raise ValidationError({'target_amount': 'Target contribution per student must be greater than zero (BR-06).'})

    def save(self, *args, **kwargs):
        if self.title is not None:
            self.title = self.title.strip()
        if self.purpose is not None:
            self.purpose = self.purpose.strip() or None
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.title} ({self.section.section_name})"


class Payment(models.Model):
    """
    Maps to 'payments' in AmbagLedger Data Dictionary (Section 4.4).
    Enforces BR-08 (amount_paid > 0), BR-10 (status IN ('VALID', 'VOID')),
    BR-11 (voided records retained for auditing), and BR-16 (ON DELETE RESTRICT).
    """

    class Status(models.TextChoices):
        VALID = 'VALID', 'Valid'
        VOID = 'VOID', 'Void'

    payment_id = models.AutoField(primary_key=True)
    drive = models.ForeignKey(
        CollectionDrive,
        on_delete=models.RESTRICT,
        db_column='drive_id',
        related_name='payments',
    )
    membership = models.ForeignKey(
        SectionMember,
        on_delete=models.RESTRICT,
        db_column='membership_id',
        related_name='payments',
    )
    amount_paid = models.DecimalField(max_digits=10, decimal_places=2)
    payment_date = models.DateTimeField(auto_now_add=True)
    status = models.CharField(
        max_length=10,
        choices=Status.choices,
        default=Status.VALID,
    )
    notes = models.TextField(blank=True, null=True)

    class Meta:
        db_table = 'payments'
        ordering = ['-payment_date', '-payment_id']
        indexes = [
            models.Index(fields=['drive', 'status'], name='idx_payment_drive_status'),
            models.Index(fields=['membership', 'status'], name='idx_payment_member_status'),
        ]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(amount_paid__gt=Decimal('0.00')),
                name='payments_amount_positive',
            ),
            models.CheckConstraint(
                condition=models.Q(status__in=['VALID', 'VOID']),
                name='payments_status_check',
            ),
        ]

    @property
    def is_valid(self):
        return self.status == self.Status.VALID

    def clean(self):
        super().clean()
        if self.amount_paid is not None and self.amount_paid <= Decimal('0.00'):
            raise ValidationError({'amount_paid': 'Payment amount must be greater than zero (BR-08).'})
        if self.notes is not None:
            self.notes = self.notes.strip() or None

    def save(self, *args, **kwargs):
        if self.notes is not None:
            self.notes = self.notes.strip() or None
        super().save(*args, **kwargs)

    def __str__(self):
        return f"PHP {self.amount_paid} – {self.membership.user.full_name} ({self.status})"


class ExpenseCategory(models.Model):
    """
    Maps to 'expense_categories' in AmbagLedger Data Dictionary (Section 4.4).
    Lookup classifications for outward disbursements (BR-15).
    """

    category_id = models.AutoField(primary_key=True)
    name = models.CharField(
        max_length=50,
        unique=True,
        validators=[MinLengthValidator(2)],
    )
    description = models.TextField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'expense_categories'
        ordering = ['name']
        verbose_name = 'Expense Category'
        verbose_name_plural = 'Expense Categories'
        constraints = [
            models.CheckConstraint(
                condition=~models.Q(name=''),
                name='expense_categories_name_not_empty',
            ),
        ]

    def clean(self):
        super().clean()
        if self.name is not None:
            self.name = self.name.strip()
            if not self.name:
                raise ValidationError({'name': 'Category name cannot be blank.'})
        if self.description is not None:
            self.description = self.description.strip() or None

    def save(self, *args, **kwargs):
        if self.name is not None:
            self.name = self.name.strip()
        if self.description is not None:
            self.description = self.description.strip() or None
        super().save(*args, **kwargs)

    def __str__(self):
        return self.name


class Disbursement(models.Model):
    """
    Maps to 'disbursements' in AmbagLedger Data Dictionary (Section 4.4).
    Enforces BR-12 (amount_spent > 0), BR-14 (mandatory PNG/JPEG receipt image),
    BR-15 (category ON DELETE RESTRICT), and BR-16 (drive ON DELETE RESTRICT).
    Receipt image bytes are persisted in PostgreSQL so files survive ephemeral
    cloud container restarts (e.g., Render free tier) and enforce RBAC on view.
    """

    ALLOWED_MIME_TYPES = ('image/png', 'image/jpeg')

    disbursement_id = models.AutoField(primary_key=True)
    drive = models.ForeignKey(
        CollectionDrive,
        on_delete=models.RESTRICT,
        db_column='drive_id',
        related_name='disbursements',
    )
    category = models.ForeignKey(
        ExpenseCategory,
        on_delete=models.RESTRICT,
        db_column='category_id',
        related_name='disbursements',
    )
    title = models.CharField(
        max_length=150,
        validators=[MinLengthValidator(2)],
    )
    vendor_name = models.CharField(
        max_length=100,
        validators=[MinLengthValidator(2)],
    )
    amount_spent = models.DecimalField(max_digits=10, decimal_places=2)
    disbursement_date = models.DateField()
    receipt_image = models.CharField(max_length=255)
    receipt_image_data = models.BinaryField()
    receipt_content_type = models.CharField(max_length=20)
    notes = models.TextField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'disbursements'
        ordering = ['-disbursement_date', '-created_at']
        indexes = [
            models.Index(fields=['drive', '-disbursement_date'], name='idx_disb_drive_date'),
        ]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(amount_spent__gt=Decimal('0.00')),
                name='disbursements_amount_positive',
            ),
            models.CheckConstraint(
                condition=~models.Q(title=''),
                name='disbursements_title_not_empty',
            ),
            models.CheckConstraint(
                condition=~models.Q(vendor_name=''),
                name='disbursements_vendor_not_empty',
            ),
            models.CheckConstraint(
                condition=~models.Q(receipt_image=''),
                name='disbursements_receipt_not_empty',
            ),
            models.CheckConstraint(
                condition=models.Q(receipt_content_type__in=['image/png', 'image/jpeg']),
                name='disbursements_receipt_mime_check',
            ),
        ]

    def clean(self):
        super().clean()
        if self.title is not None:
            self.title = self.title.strip()
            if not self.title:
                raise ValidationError({'title': 'Disbursement title cannot be blank.'})
        if self.vendor_name is not None:
            self.vendor_name = self.vendor_name.strip()
            if not self.vendor_name:
                raise ValidationError({'vendor_name': 'Vendor name cannot be blank.'})
        if self.amount_spent is not None and self.amount_spent <= Decimal('0.00'):
            raise ValidationError({'amount_spent': 'Disbursement amount must be greater than zero (BR-12).'})
        if self.notes is not None:
            self.notes = self.notes.strip() or None

    def save(self, *args, **kwargs):
        if self.title is not None:
            self.title = self.title.strip()
        if self.vendor_name is not None:
            self.vendor_name = self.vendor_name.strip()
        if self.notes is not None:
            self.notes = self.notes.strip() or None
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.title} – PHP {self.amount_spent} ({self.vendor_name})"
