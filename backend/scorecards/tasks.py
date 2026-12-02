from celery import shared_task

from scorecards import services
from tenancy.context import all_company_ids, tenant_context


@shared_task(ignore_result=True)
def remind_scorecards() -> int:
    """Every few minutes: a day after each interview, whoever hasn't sent their
    scorecard is reminded, once."""
    total = 0
    for company_id in all_company_ids():
        with tenant_context(company_id):
            total += services.remind_due()
    return total
