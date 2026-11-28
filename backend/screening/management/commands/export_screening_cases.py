"""People's corrections, as labeled cases for measuring the matching.

    docker compose exec backend python manage.py export_screening_cases > cases.jsonl

One JSON line per correction that still applies. Each line has the requirement,
the résumé as the matching reads it (redacted passages only), Terna's verdict
and the person's. There are no names, no contact data and no free-text reasons:
only what an evaluation needs to compare the matching with people.
"""

import json

from django.core.management.base import BaseCommand

from screening.analysis import analysis_passages
from screening.models import ResumeExtraction, VerdictOverride
from tenancy.context import all_company_ids, tenant_context


def cases():
    for company_id in all_company_ids():
        with tenant_context(company_id):
            rows = VerdictOverride.objects.select_related("application__job", "requirement")
            for row in rows.order_by("decided_at"):
                requirement, application = row.requirement, row.application
                if requirement.text != row.requirement_text or not application.resume_id:
                    continue
                passages = analysis_passages(application.resume_id)
                if not passages:
                    continue
                language = (
                    ResumeExtraction.objects.filter(resume_id=application.resume_id)
                    .values_list("language", flat=True)
                    .first()
                )
                yield {
                    "requirement": {"text": requirement.text, "kind": requirement.kind},
                    "job_language": application.job.language,
                    "resume_language": language or "es",
                    "passages": [
                        {
                            "section": passage.section,
                            "text": passage.redacted,
                            "periods": [
                                {key: period[key] for key in ("text", "start", "end", "ongoing")}
                                for period in passage.periods
                            ],
                        }
                        for passage in passages
                    ],
                    "suggested": row.suggested or None,
                    "decided": row.verdict,
                }


class Command(BaseCommand):
    help = "Print people's screening corrections as JSON lines, without personal data."

    def handle(self, *args, **options) -> None:
        count = 0
        for case in cases():
            self.stdout.write(json.dumps(case, ensure_ascii=False))
            count += 1
        self.stderr.write(f"{count} labeled case(s).")
