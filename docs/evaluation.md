# How the matching is measured

Terna's screening suggests a verdict for each requirement: meets, partial, or no evidence. If the matching gets worse and nobody notices, that's worse than having no matching. So it is measured on every change, like the tests: against a labeled set, with the real model, in CI.

## The labeled set

`backend/screening/evaluation/cases.py`: 8 synthetic résumés and 58 requirements, each labeled with the verdict a recruiter would give. Every person and company in it is made up.

- **Spanish and English, both ways.** English jobs against Spanish résumés, and the other way round.
- **Roles beyond software.** Backend, data, design, sales, accounting, warehouse.
- **The hard cases are labeled as such**, with what makes them hard:
  - aliases: "EKS" is Kubernetes, "JS" is JavaScript, "Salesforce" is a CRM;
  - synonyms across languages: "conciliaciones bancarias" and "bank reconciliation";
  - meaning with no shared words: "Zero-downtime database migrations" and "Migraciones de PostgreSQL sin tiempo de inactividad";
  - years from partial dates, such as "mar 2021 – actual" and "2016 – 2018" (9.9 years is not 10);
  - language levels: B2 when C1 is asked;
  - false friends: Java is not JavaScript, Excel is not Power BI.
- **Evidence.** Each case that should be met names the fragment of the line that proves it, so the evaluation also checks that the evidence points at the right line.

Labels are people's judgment, not the matcher's output. When they disagree, the report lists the case.

## What is measured

`python manage.py evaluate_matching` runs each résumé through the same steps as production: passages, redaction, the local model (`paraphrase-multilingual-MiniLM-L12-v2`, pinned revision) and matching. Dates are judged as of 2026-11-01, so years of experience don't drift. Then it compares the verdicts with the labels:

- **Precision and recall per verdict.**
  - For "meets", precision protects candidates' trust: a meets that isn't true is the worst mistake.
  - For "no evidence", recall says we don't invent evidence.
- **Accuracy** over all cases.
- **Evidence on the expected line:** among the cases that name a fragment, how often one of the cited passages contains it.

## Floors

CI fails if any of these drops:

| Metric | Floor | Why there |
|---|---|---|
| accuracy | 0.85 | A few points under today's 0.91 |
| precision.meets | 0.90 | Claiming evidence that isn't there misleads the recruiter |
| recall.meets | 0.85 | Missing evidence that is there buries good candidates |
| precision.no_evidence | 0.80 | |
| recall.no_evidence | 0.90 | Inventing evidence is what a looser threshold does first |
| evidence | 0.90 | A right verdict pointing at the wrong line is still wrong to a reader |

"Partial" has no floor of its own: the set has only three partial cases. They still count in accuracy.

**The gate is tested on every run.** The CI job evaluates a second time with the similarity threshold lowered from 0.50 to 0.35, and that run must fail. If it ever passes, the floors are too loose to catch a worse matching, and CI fails.

## Results (2026-11-28)

| Verdict | Precision | Recall | Cases |
|---|---|---|---|
| meets | 1.00 | 0.88 | 40 |
| partial | 0.50 | 1.00 | 3 |
| no_evidence | 0.88 | 1.00 | 15 |

**Accuracy:** 0.91 · **Evidence on the expected line:** 0.95

With the threshold lowered to 0.35, accuracy drops to 0.84 and no-evidence recall to 0.67, so the run fails, as it should.

Where it still disagrees with people:

| Résumé | Requirement | Expected | Got | Why |
|---|---|---|---|---|
| Valentina Cruz | Kubernetes operations | meets | partial | "Opero los clústeres de Kubernetes": the skill is found, "operations" isn't, and the line isn't close enough in meaning to back it up |
| Valentina Cruz | Zero-downtime database migrations | meets | partial | The meaning is found (0.5–0.7) but isn't strong enough to meet on its own |
| Daniela Ríos | Cartera de clientes en el sector industrial | meets | partial | "industrial" is found, "cartera de clientes" isn't, and "40 accounts" isn't recognized as one |
| Jorge Pineda | Liderazgo de equipos de trabajo | meets | no evidence | "Coordino un equipo de 15" leads a team without saying "liderazgo" |
| Paula Méndez | Modelos de pronóstico de demanda | meets | no evidence | "Forecasting models" in English stays under the threshold |

Every miss is a cautious one: no requirement gets "meets" without evidence. These are what the next changes should improve, for example with synonyms or a larger model.

## Running it

With the stack built:

```sh
scripts/evaluate_matching.sh                         # the report, in the terminal
scripts/evaluate_matching.sh --summary /eval/report.md   # also written to .eval/report.md
scripts/evaluate_matching.sh --semantic-low 0.35     # try another threshold
```

CI runs the same script in the **Matching quality** job, and publishes the report in the job summary. The model is cached between runs, so the job takes a few minutes, most of them building the ml image.

## Growing the set from people's corrections

When a recruiter corrects a verdict (#42), the correction is a case labeled by a person. To export them, without names, contact details or the free-text reasons, and evaluate with them:

```sh
docker compose exec backend python manage.py export_screening_cases > corrections.jsonl
scripts/evaluate_matching.sh --cases /eval/corrections.jsonl   # after copying it to .eval/
```

Corrections that show something the synthetic set misses are worth adding to `cases.py`, rewritten as a synthetic résumé.
