import re
from django import forms
from .models import MAX_ACTIVE_STUDENTS, Section, SectionMember

STUDENT_ID_PATTERN = re.compile(r'^[A-Za-z0-9-]+$')


class SectionForm(forms.ModelForm):
    class Meta:
        model = Section
        fields = ['section_name', 'academic_term']
        labels = {
            'section_name': 'Class Section Name',
            'academic_term': 'Academic Term',
        }
        widgets = {
            'section_name': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'e.g., CSIT327-G1',
                'maxlength': '100',
            }),
            'academic_term': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'e.g., 1st Semester 2026-2027',
                'maxlength': '50',
            }),
        }
        help_texts = {
            'section_name': 'Course code and section identifier (e.g., CSIT327-G1).',
            'academic_term': 'Semester and academic year for this class ledger.',
        }

    def __init__(self, *args, treasurer=None, **kwargs):
        self.treasurer = treasurer
        super().__init__(*args, **kwargs)

    def clean_section_name(self):
        value = self.cleaned_data.get('section_name', '').strip()
        if not value:
            raise forms.ValidationError('Section name cannot be blank.')
        if len(value) < 2:
            raise forms.ValidationError('Section name must be at least 2 characters long.')
        return value

    def clean_academic_term(self):
        value = self.cleaned_data.get('academic_term', '').strip()
        if not value:
            raise forms.ValidationError('Academic term cannot be blank.')
        if len(value) < 4:
            raise forms.ValidationError('Academic term must be at least 4 characters long.')
        return value

    def clean(self):
        cleaned_data = super().clean()
        section_name = cleaned_data.get('section_name')
        academic_term = cleaned_data.get('academic_term')
        treasurer = self.treasurer or (self.instance.treasurer if self.instance.treasurer_id else None)

        if treasurer and section_name and academic_term:
            qs = Section.objects.filter(
                treasurer=treasurer,
                section_name__iexact=section_name,
                academic_term__iexact=academic_term,
            )
            if self.instance.pk:
                qs = qs.exclude(pk=self.instance.pk)
            if qs.exists():
                raise forms.ValidationError(
                    f'You already manage a section named "{section_name}" for "{academic_term}".'
                )

        return cleaned_data


class JoinSectionForm(forms.Form):
    invite_code = forms.CharField(
        max_length=10,
        label='Section Invite Code',
        widget=forms.TextInput(attrs={
            'class': 'form-control',
            'placeholder': 'e.g., A8K29P4X',
            'style': 'text-transform: uppercase; letter-spacing: 0.08em;',
        }),
        help_text='Enter the 8-character alphanumeric invite code provided by your class treasurer.',
    )
    student_id_number = forms.CharField(
        max_length=20,
        label='University Student ID Number',
        widget=forms.TextInput(attrs={
            'class': 'form-control',
            'placeholder': 'e.g., 24-1585-641',
        }),
        help_text='Your official institutional ID number (letters, numbers, and hyphens only).',
    )

    def __init__(self, *args, user=None, **kwargs):
        self.user = user
        super().__init__(*args, **kwargs)

    def clean_invite_code(self):
        code = self.cleaned_data.get('invite_code', '').strip().upper()
        if not code:
            raise forms.ValidationError('Invite code is required.')
        if not code.isalnum():
            raise forms.ValidationError('Invite code must contain only letters and numbers.')
        try:
            section = Section.objects.get(invite_code=code)
        except Section.DoesNotExist:
            raise forms.ValidationError('Invalid invite code. No matching class section was found.')
        self.cleaned_data['section'] = section
        return code

    def clean_student_id_number(self):
        student_id = self.cleaned_data.get('student_id_number', '').strip()
        if not student_id:
            raise forms.ValidationError('Student ID number cannot be blank.')
        if len(student_id) < 3:
            raise forms.ValidationError('Student ID number must be at least 3 characters long.')
        if not STUDENT_ID_PATTERN.match(student_id):
            raise forms.ValidationError(
                'Student ID number may only contain letters, digits, and hyphens (e.g., 24-1585-641).'
            )
        return student_id

    def clean(self):
        cleaned_data = super().clean()
        section = cleaned_data.get('section')
        student_id = cleaned_data.get('student_id_number')
        if not section or not self.user:
            return cleaned_data

        # BR-04: Student can only be enrolled once per section
        existing_membership = SectionMember.objects.filter(section=section, user=self.user).first()
        if existing_membership:
            if existing_membership.is_active:
                raise forms.ValidationError(
                    f'You are already enrolled in {section.section_name} ({section.academic_term}).'
                )
            raise forms.ValidationError(
                f'Your enrollment in {section.section_name} ({section.academic_term}) is currently marked as Removed. '
                f'Please contact your class treasurer to reactivate your roster status.'
            )

        # Prevent duplicate Student ID numbers within the same class section
        if student_id and SectionMember.objects.filter(
            section=section,
            student_id_number__iexact=student_id,
        ).exists():
            raise forms.ValidationError(
                f'Student ID "{student_id}" is already registered in {section.section_name}. '
                f'Please verify your ID number or contact your treasurer.'
            )

        # BR-05: Section roster cannot exceed 50 active students
        if section.active_member_count >= MAX_ACTIVE_STUDENTS:
            raise forms.ValidationError(
                f'{section.section_name} has reached its maximum capacity of {MAX_ACTIVE_STUDENTS} active students.'
            )

        return cleaned_data