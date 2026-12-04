from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import IntegrityError, transaction
from django.db.models import Count, Q, RestrictedError
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from accounts.decorators import member_required, treasurer_required
from .forms import JoinSectionForm, SectionForm
from .models import MAX_ACTIVE_STUDENTS, Section, SectionMember, generate_invite_code


def _get_owned_section_or_403(request, section_id):
    """Fetch section by PK and enforce that request.user is its owning Treasurer."""
    section = get_object_or_404(Section.objects.select_related('treasurer'), section_id=section_id)
    if section.treasurer_id != request.user.user_id:
        return None, render(request, '403.html', {'required_role': 'Section Owner (Treasurer)'}, status=403)
    return section, None


# ---------------------------------------------------------------------------
# TREASURER VIEWS (F-02 Section CRUD & F-03 Roster Moderation)
# ---------------------------------------------------------------------------

@login_required
@treasurer_required
def section_list(request):
    sections = (
        Section.objects.filter(treasurer=request.user)
        .select_related('treasurer')
        .annotate(
            annotated_active_count=Count(
                'memberships',
                filter=Q(memberships__is_active=True),
            )
        )
    )
    return render(request, 'sections/section_list.html', {
        'sections': sections,
        'max_students': MAX_ACTIVE_STUDENTS,
    })


@login_required
@treasurer_required
def section_create(request):
    if request.method == 'POST':
        form = SectionForm(request.POST, treasurer=request.user)
        if form.is_valid():
            section = None
            for _ in range(5):
                try:
                    with transaction.atomic():
                        section = form.save(commit=False)
                        section.treasurer = request.user
                        section.invite_code = generate_invite_code()
                        section.save()
                    break
                except IntegrityError:
                    section = None
                    continue

            if section is None:
                messages.error(
                    request,
                    'Could not generate a unique invite code right now. Please try submitting again.',
                )
            else:
                messages.success(
                    request,
                    f'Section "{section.section_name}" created! Invite Code: {section.invite_code}',
                )
                return redirect('sections:section_detail', section_id=section.section_id)
        else:
            messages.error(request, 'Could not create section. Please correct the highlighted errors below.')
    else:
        form = SectionForm(treasurer=request.user)

    return render(request, 'sections/section_form.html', {
        'form': form,
        'is_edit': False,
    })


@login_required
@treasurer_required
def section_detail(request, section_id):
    section, forbidden_response = _get_owned_section_or_403(request, section_id)
    if forbidden_response:
        return forbidden_response

    memberships = list(section.memberships.select_related('user').all())
    active_count = sum(1 for m in memberships if m.is_active)

    from ledger.services import get_annotated_section_drives
    drives, _ = get_annotated_section_drives(section, active_count=active_count)

    return render(request, 'sections/section_detail.html', {
        'section': section,
        'memberships': memberships,
        'active_count': active_count,
        'max_students': MAX_ACTIVE_STUDENTS,
        'drives': drives,
    })


@login_required
@treasurer_required
def section_update(request, section_id):
    section, forbidden_response = _get_owned_section_or_403(request, section_id)
    if forbidden_response:
        return forbidden_response

    if request.method == 'POST':
        form = SectionForm(request.POST, instance=section, treasurer=request.user)
        if form.is_valid():
            with transaction.atomic():
                form.save()
            messages.success(request, f'Section "{section.section_name}" updated.')
            return redirect('sections:section_detail', section_id=section.section_id)
        else:
            messages.error(request, 'Could not update section. Please correct the highlighted errors below.')
    else:
        form = SectionForm(instance=section, treasurer=request.user)

    return render(request, 'sections/section_form.html', {
        'form': form,
        'section': section,
        'is_edit': True,
    })


@login_required
@treasurer_required
def section_delete(request, section_id):
    section, forbidden_response = _get_owned_section_or_403(request, section_id)
    if forbidden_response:
        return forbidden_response

    if request.method == 'POST':
        section_name = section.section_name
        try:
            with transaction.atomic():
                section.delete()
            messages.success(request, f'Section "{section_name}" has been deleted.')
            return redirect('sections:section_list')
        except RestrictedError:
            messages.error(
                request,
                f'Cannot delete "{section_name}" because it has linked collection drives.',
            )
            return redirect('sections:section_detail', section_id=section.section_id)

    return render(request, 'sections/section_confirm_delete.html', {
        'section': section,
        'active_count': section.active_member_count,
    })


@login_required
@treasurer_required
@require_POST
def toggle_member_status(request, section_id, membership_id):
    section, forbidden_response = _get_owned_section_or_403(request, section_id)
    if forbidden_response:
        return forbidden_response

    with transaction.atomic():
        locked_section = Section.objects.select_for_update().get(section_id=section.section_id)
        membership = get_object_or_404(
            SectionMember.objects.select_related('user'),
            membership_id=membership_id,
            section=locked_section,
        )

        # BR-05: Enforce 50 active student cap atomically before reactivating a removed student
        if not membership.is_active and locked_section.active_member_count >= MAX_ACTIVE_STUDENTS:
            messages.error(
                request,
                f'Cannot reactivate {membership.user.full_name}: roster is at the {MAX_ACTIVE_STUDENTS}-student limit.',
            )
            return redirect('sections:section_detail', section_id=locked_section.section_id)

        membership.is_active = not membership.is_active
        membership.save(update_fields=['is_active'])

    status_label = 'Active' if membership.is_active else 'Removed'
    messages.success(
        request,
        f'Updated {membership.user.full_name} ({membership.student_id_number}) status to {status_label}.',
    )
    return redirect('sections:section_detail', section_id=section.section_id)


@login_required
@treasurer_required
def remove_member(request, section_id, membership_id):
    section, forbidden_response = _get_owned_section_or_403(request, section_id)
    if forbidden_response:
        return forbidden_response

    membership = get_object_or_404(
        SectionMember.objects.select_related('user'),
        membership_id=membership_id,
        section=section,
    )

    if request.method == 'POST':
        student_name = membership.user.full_name
        try:
            with transaction.atomic():
                membership.delete()
            messages.success(request, f'Removed {student_name} from {section.section_name}.')
        except RestrictedError:
            messages.error(
                request,
                f'Cannot permanently delete {student_name} because they have linked payment records. Deactivate them instead.',
            )
        return redirect('sections:section_detail', section_id=section.section_id)

    return render(request, 'sections/member_confirm_remove.html', {
        'section': section,
        'membership': membership,
    })


# ---------------------------------------------------------------------------
# MEMBER VIEWS (F-03 Join via Invite Code & View Joined Sections)
# ---------------------------------------------------------------------------

@login_required
@member_required
def member_section_list(request):
    memberships = SectionMember.objects.filter(user=request.user).select_related(
        'section', 'section__treasurer'
    )
    return render(request, 'sections/member_section_list.html', {
        'memberships': memberships,
    })


@login_required
@member_required
def join_section(request):
    if request.method == 'POST':
        form = JoinSectionForm(request.POST, user=request.user)
        if form.is_valid():
            section = form.cleaned_data['section']
            student_id = form.cleaned_data['student_id_number']
            try:
                with transaction.atomic():
                    locked_section = Section.objects.select_for_update().get(pk=section.pk)

                    # Atomic re-checks under row lock to prevent concurrent race conditions (BR-04, BR-05)
                    if SectionMember.objects.filter(section=locked_section, user=request.user).exists():
                        messages.error(request, 'You are already enrolled in this class section.')
                        return redirect('sections:member_section_list')

                    if SectionMember.objects.filter(
                        section=locked_section,
                        student_id_number__iexact=student_id,
                    ).exists():
                        messages.error(
                            request,
                            f'Student ID "{student_id}" is already registered in {locked_section.section_name}.',
                        )
                        return redirect('sections:join_section')

                    if locked_section.active_member_count >= MAX_ACTIVE_STUDENTS:
                        messages.error(
                            request,
                            f'{locked_section.section_name} has reached its maximum capacity of {MAX_ACTIVE_STUDENTS} active students.',
                        )
                        return redirect('sections:join_section')

                    SectionMember.objects.create(
                        section=locked_section,
                        user=request.user,
                        student_id_number=student_id,
                    )
            except IntegrityError:
                messages.error(request, 'You are already enrolled in this class section.')
                return redirect('sections:member_section_list')

            messages.success(
                request,
                f'Successfully joined {section.section_name} ({section.academic_term})!',
            )
            return redirect('sections:member_section_detail', section_id=section.section_id)
        else:
            messages.error(request, 'Could not join class section. Please review the errors below.')
    else:
        form = JoinSectionForm(user=request.user)

    return render(request, 'sections/join_section.html', {
        'form': form,
    })


@login_required
@member_required
def member_section_detail(request, section_id):
    section = get_object_or_404(
        Section.objects.select_related('treasurer').annotate(
            annotated_active_count=Count('memberships', filter=Q(memberships__is_active=True)),
        ),
        section_id=section_id,
    )
    membership = SectionMember.objects.filter(section=section, user=request.user).first()
    if not membership:
        return render(request, '403.html', {'required_role': 'Enrolled Class Member'}, status=403)

    from ledger.services import get_annotated_section_drives
    drives, active_count = get_annotated_section_drives(
        section, active_count=section.annotated_active_count,
    )

    return render(request, 'sections/member_section_detail.html', {
        'section': section,
        'membership': membership,
        'active_count': active_count,
        'max_students': MAX_ACTIVE_STUDENTS,
        'drives': drives,
    })