from ..models import Person


def person_display_names(person_ids):
    """Read names for authorized person references, including historical staff."""
    ids = {value for value in person_ids if value is not None}
    names = dict.fromkeys(ids, "姓名未维护")
    if ids:
        names.update(Person.objects.filter(pk__in=ids).values_list("pk", "name"))
    return names
