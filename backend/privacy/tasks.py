from celery import shared_task

from privacy import retention
from tenancy.context import all_company_ids, tenant_context
from tenancy.tasks import tenant_task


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


@tenant_task(ignore_result=True)
def send_request_email(company_id: str, request_id: int, what: str, to: str) -> None:
    """One email about a data request. The address comes with the task: after an
    erasure, it's no longer anywhere else."""
    from django.core.mail import EmailMultiAlternatives

    from privacy import emails, requests
    from privacy.models import DataRequest
    from tenancy.models import Company

    request = DataRequest.objects.filter(pk=request_id).first()
    if request is None or not to:
        return
    url = ""
    if what == "confirm":
        url = emails.app_url(f"/data-requests/{requests.confirm_token(request)}")
    elif what == "export":
        url = emails.app_url(f"/api/data-requests/export/{requests.export_token(request)}/")
    company = Company.objects.values_list("name", flat=True).get()
    subject, body = emails.compose(request, what, company, url)
    EmailMultiAlternatives(subject, body, None, [to]).send()


@tenant_task(ignore_result=True)
def build_export(company_id: str, request_id: int) -> None:
    """Make the access export, then resolve the request and send the link."""
    from privacy import export, requests
    from privacy.models import DataRequest

    request = DataRequest.objects.filter(pk=request_id).select_related("candidate").first()
    if request is None or request.candidate is None or not request.open:
        return
    key = export.build(request)
    requests.export_done(request, key)


@shared_task(ignore_result=True)
def watch_requests() -> int:
    """Hourly: alert admins of requests close to their deadline; drop expired exports."""
    from privacy import requests

    total = 0
    for company_id in all_company_ids():
        with tenant_context(company_id):
            total += requests.alert_due()
            requests.expire_exports()
    return total


@tenant_task(ignore_result=True)
def erase_person(company_id: str, request_id: int) -> None:
    """A cancellation request: erase the person's data, then answer them."""
    from privacy import requests
    from privacy.models import DataRequest

    request = DataRequest.objects.filter(pk=request_id).select_related("candidate").first()
    if request is None or not request.open:
        return
    requests.erase(request)
