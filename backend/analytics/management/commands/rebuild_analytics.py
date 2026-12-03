from django.core.management.base import BaseCommand

from analytics import projection
from analytics.models import ApplicationFact
from events.models import AuditEvent
from tenancy.context import all_company_ids, tenant_context


class Command(BaseCommand):
    help = "Rebuild analytics' tables from each company's audit log."

    def add_arguments(self, parser) -> None:
        parser.add_argument(
            "--if-empty",
            action="store_true",
            help="Only for companies with history but no analytics yet (first start).",
        )

    def handle(self, *args, if_empty: bool = False, **options) -> None:
        for company_id in all_company_ids():
            with tenant_context(company_id):
                if if_empty and (
                    ApplicationFact.objects.exists() or not AuditEvent.objects.exists()
                ):
                    continue
                replayed = projection.rebuild()
            self.stdout.write(f"{company_id}: {replayed} events replayed")
