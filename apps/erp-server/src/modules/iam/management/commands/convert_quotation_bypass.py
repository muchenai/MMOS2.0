import json

from django.core.exceptions import PermissionDenied
from django.core.management.base import BaseCommand, CommandError
from django.core.serializers.json import DjangoJSONEncoder
from ninja.errors import HttpError

from modules.iam.models import User
from modules.iam.services import (
    apply_quotation_bypass_conversion,
    preview_quotation_bypass_conversion,
)


class Command(BaseCommand):
    help = "Preview exact quotation bypass source conversion; apply only with reviewed fingerprint."

    def add_arguments(self, parser):
        parser.add_argument("--actor-id", type=int, required=True)
        parser.add_argument("--apply-fingerprint")

    def handle(self, *args, **options):
        actor = User.objects.filter(pk=options["actor_id"]).first()
        if not actor:
            raise CommandError("Actor not found")
        try:
            result = (
                apply_quotation_bypass_conversion(actor, options["apply_fingerprint"])
                if options["apply_fingerprint"]
                else preview_quotation_bypass_conversion(actor)
            )
        except (HttpError, PermissionDenied) as error:
            raise CommandError(str(error)) from error
        self.stdout.write(json.dumps(result, cls=DjangoJSONEncoder, ensure_ascii=False, indent=2))
