"""A job with questions, a candidate who applied and was invited, and their browser."""

import re

import pytest
from django.core import mail
from rest_framework.test import APIClient

from candidates.tests.conftest import (  # noqa: F401 (pytest fixtures)
    _isolated_storage_and_throttles,
    instant,
)

QUESTIONS = [
    {"text": "Introduce yourself.", "formats": ["audio", "video"], "attempts": 2},
    {"text": "Why us?", "formats": ["text"]},
    {"text": "One take only.", "formats": ["video"], "attempts": 1, "max_seconds": 30},
]


@pytest.fixture
def job(acme, job_payload):
    client = acme.client("recruiter")
    job = client.post("/api/jobs/", job_payload(questions=QUESTIONS), format="json").json()
    client.post(f"/api/jobs/{job['id']}/publish/")
    return job


def invite(acme, job, deliver) -> str:
    recruiter = acme.client("recruiter")
    application = recruiter.get(f"/api/jobs/{job['id']}/applications/").json()[0]
    mail.outbox.clear()
    recruiter.post(f"/api/applications/{application['id']}/answers/invite/")
    deliver()
    [message] = [m for m in mail.outbox if "/answers/" in m.body]
    return re.search(r"/answers/(\S+)", message.body).group(1)


@pytest.fixture
def token(acme, job, instant, deliver) -> str:  # noqa: F811 (the fixture)
    from candidates.tests.conftest import Visitor

    visitor = Visitor(acme, job)
    assert visitor.apply(visitor.upload(b"%PDF-1.4 minimal")).status_code == 202
    deliver()
    return invite(acme, job, deliver)


@pytest.fixture
def candidate() -> APIClient:
    return APIClient()
