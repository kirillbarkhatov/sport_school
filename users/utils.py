from django.db.models import QuerySet

from members.models import PersonMergeRedirect
from organizations.permissions import authorize, is_privileged  # noqa: F401
from school.models import Athlete, Class, Coach, FamilyMember, Group, Person


def get_person_queryset_for_user(user) -> QuerySet:
    redirected_sources = PersonMergeRedirect.objects.filter(is_active=True).values_list("source_person_id", flat=True)
    if is_privileged(user):
        return Person.objects.exclude(id__in=redirected_sources)

    family_ids = user.get_accessible_family_ids()
    person_ids = list(FamilyMember.objects.filter(family_id__in=family_ids).values_list("person_id", flat=True))
    if user.person_id:
        person_ids.append(user.person_id)

    if not person_ids:
        return Person.objects.none()

    unique_ids = list(set(person_ids))
    return Person.objects.filter(id__in=unique_ids).exclude(id__in=redirected_sources)


def _person_of(user):
    from organizations.auth import person_for
    from organizations.scoping import scope_organization

    return person_for(user, scope_organization()) or (user.person if user.person_id else None)


def get_athlete_queryset_for_user(user) -> QuerySet:
    """BL-73: те же спортсмены, что в Кабинете, — дети семей, где пользователь представитель, и он сам (18+)."""
    if is_privileged(user):
        return Athlete.objects.all()

    from school.visibility import visible_athletes

    return visible_athletes(_person_of(user))


def get_group_queryset_for_user(user) -> QuerySet:
    if is_privileged(user):
        return Group.objects.all()

    athlete_ids = get_athlete_queryset_for_user(user).values_list("id", flat=True)
    return Group.objects.filter(athletes__id__in=athlete_ids).distinct()


def get_class_queryset_for_user(user) -> QuerySet:
    if is_privileged(user):
        return Class.objects.all()

    athlete_ids = get_athlete_queryset_for_user(user).values_list("id", flat=True)
    return Class.objects.filter(enrollments__athlete_id__in=athlete_ids).distinct()


def get_user_linked_athlete_queryset(user) -> QuerySet:
    return Athlete.objects.filter(user_links__user=user)


def get_coach_club_ids_for_user(user) -> set[int]:
    if not user.person_id:
        return set()
    coach = Coach.objects.select_related("person__club").filter(person_id=user.person_id).first()
    if not coach or not coach.person or not coach.person.club_id:
        return set()
    return {coach.person.club_id}


def get_available_athlete_queryset_for_user(user) -> QuerySet:
    """Спортсмены, доступные пользователю на сайте. Только чтение (D27, BL-73), неподтверждённый не видит никого."""
    if is_privileged(user):
        return Athlete.objects.all()

    coach_club_ids = get_coach_club_ids_for_user(user)
    if coach_club_ids:
        return Athlete.objects.filter(person__club_id__in=coach_club_ids)

    if not user.is_approved:
        return Athlete.objects.none()
    # BL-73: связи UserAthleteLink больше не читаются — видимость считается одной функцией
    return get_athlete_queryset_for_user(user)
