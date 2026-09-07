from django.contrib.auth.models import AbstractUser


class User(AbstractUser):
    """Extensible ERP user; business-specific identity fields remain undecided."""

    pass
