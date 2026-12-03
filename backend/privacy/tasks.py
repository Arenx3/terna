from celery import shared_task

from privacy import retention
from tenancy.context import all_company_ids, tenant_context


@shared_task(ignore_result=True)
def purge_expired() -> int:
    """Daily: announce what's coming, then purge what's due and was announced.
    Each company in its own context; an application that fails waits for tomorrow."""
    total = 0
    for company_id in all_company_ids():
        with tenant_context(company_id):
            retention.announce()
            total += retention.purge()
    return total
