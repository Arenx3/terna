from celery import shared_task

from analytics import alerts
from tenancy.context import all_company_ids, tenant_context


@shared_task(ignore_result=True)
def alert_waiting() -> int:
    """Every hour: candidates who have waited on the team too long, once per wait."""
    total = 0
    for company_id in all_company_ids():
        with tenant_context(company_id):
            total += alerts.alert()
    return total
