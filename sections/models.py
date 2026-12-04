import secrets
import string
from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinLengthValidator, RegexValidator
from django.db import models

MAX_ACTIVE_STUDENTS = 50

invite_code_validator = RegexValidator(
    regex=r'^[A-Z0-9]{6,10}$',
    message='Invite code must be 6 to 10 uppercase alphanumeric characters.',
)

student_id_validator = RegexValidator(
    regex=r'^[A-Za-z0-9-]+$',
    message='Student ID number may only contain letters, digits, and hyphens.',
)


def generate_invite_code(length=8):
    """Generate a unique uppercase alphanumeric invite code (BR-03)."""
    alphabet = string.ascii_uppercase + string.digits
    while True:
        code = ''.join(secrets.choice(alphabet) for _ in range(length))
        if not Section.objects.filter(invite_code=code).exists():
            return code


class Section(models.Model):
    section_id = models.AutoField(primary_key=True)
    treasurer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.RESTRICT,
        db_column='treasurer_id',
        related_name='managed_sections',
    )
    section_name = models.CharField(
        max_length=100,
        validators=[MinLengthValidator(2)],
    )
    academic_term = models.CharField(
        max_length=50,
        validators=[MinLengthValidator(4)],
    )
    invite_code = models.CharField(
        max_length=10,
        unique=True,
        validators=[invite_code_validator],
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'sections'
        ordering = ['-created_at']
        constraints = [
            models.CheckConstraint(
                condition=~models.Q(section_name=''),
                name='sections_name_not_empty',
            ),
            models.CheckConstraint(
                condition=~models.Q(academic_term=''),
                name='sections_term_not_empty',
            ),
            models.CheckConstraint(
                condition=~models.Q(invite_code=''),
                name='sections_invite_code_not_empty',
            ),
        ]

    @property
    def active_member_count(self):
        return self.memberships.filter(is_active=True).count()

    @property
    def has_roster_capacity(self):
        return self.active_member_count < MAX_ACTIVE_STUDENTS

    def clean(self):
        super().clean()
        if self.section_name:
            self.section_name = self.section_name.strip()
            if not self.section_name:
                raise ValidationError({'section_name': 'Section name cannot be blank.'})
        if self.academic_term:
            self.academic_term = self.academic_term.strip()
            if not self.academic_term:
                raise ValidationError({'academic_term': 'Academic term cannot be blank.'})
        if self.invite_code:
            self.invite_code = self.invite_code.strip().upper()

    def save(self, *args, **kwargs):
        if self.section_name is not None:
            self.section_name = self.section_name.strip()
        if self.academic_term is not None:
            self.academic_term = self.academic_term.strip()
        if not self.invite_code:
            self.invite_code = generate_invite_code()
        else:
            self.invite_code = self.invite_code.strip().upper()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.section_name} ({self.academic_term})"


class SectionMember(models.Model):
    membership_id = models.AutoField(primary_key=True)
    section = models.ForeignKey(
        Section,
        on_delete=models.CASCADE,
        db_column='section_id',
        related_name='memberships',
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        db_column='user_id',
        related_name='section_memberships',
    )
    student_id_number = models.CharField(
        max_length=20,
        validators=[MinLengthValidator(3), student_id_validator],
    )
    is_active = models.BooleanField(default=True)
    joined_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'section_members'
        ordering = ['-is_active', 'joined_at']
        indexes = [
            models.Index(fields=['section', 'is_active'], name='idx_secmem_section_active'),
            models.Index(fields=['user', 'is_active'], name='idx_secmem_user_active'),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=['section', 'user'],
                name='unique_section_user',
            ),
            models.CheckConstraint(
                condition=~models.Q(student_id_number=''),
                name='section_members_student_id_not_empty',
            ),
        ]

    def clean(self):
        super().clean()
        if self.student_id_number:
            self.student_id_number = self.student_id_number.strip()
            if not self.student_id_number:
                raise ValidationError({'student_id_number': 'Student ID number cannot be blank.'})

    def save(self, *args, **kwargs):
        if self.student_id_number is not None:
            self.student_id_number = self.student_id_number.strip()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.user.full_name} ({self.student_id_number}) – {self.section.section_name}"