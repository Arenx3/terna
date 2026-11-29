"""The evaluation's own arithmetic, and that the labeled set runs end to end. The real
model runs in the CI job "Matching quality" (scripts/evaluate_matching.sh)."""

from screening.evaluation import run
from screening.evaluation.cases import MEETS, NO, PARTIAL, RESUMES, Case


def outcome(expected: str, got: str, cited: bool | None = None) -> run.Outcome:
    return run.Outcome("someone", Case("a requirement", expected), got, cited)


def test_precision_recall_and_evidence_per_verdict():
    outcomes = [
        outcome(MEETS, MEETS, True),
        outcome(MEETS, PARTIAL, True),
        outcome(NO, NO),
        outcome(NO, MEETS),
        outcome(PARTIAL, PARTIAL, False),
    ]
    scores = run.metrics(outcomes)
    assert scores["accuracy"] == 3 / 5
    assert scores["precision.meets"] == 1 / 2
    assert scores["recall.meets"] == 1 / 2
    assert scores["recall.no_evidence"] == 1 / 2
    assert scores["precision.no_evidence"] == 1.0
    assert scores["evidence"] == 2 / 3


def test_a_metric_under_its_floor_is_a_failure_and_the_report_says_where():
    outcomes = [outcome(MEETS, NO, False), outcome(NO, NO)]
    scores = run.metrics(outcomes)
    problems = run.failures(scores)
    assert any(problem.startswith("recall.meets") for problem in problems)
    text = run.report(outcomes, scores)
    assert "| meets |" in text
    assert "### Where it disagrees with people" in text
    assert "❌" in text


def test_the_labeled_set_runs_through_the_real_pipeline(model):
    outcomes = run.evaluate(model.encode)
    assert len(outcomes) == sum(len(resume.cases) for resume in RESUMES)
    assert {o.got for o in outcomes} <= {MEETS, PARTIAL, NO}
    # Labels cover every verdict, in both languages.
    assert {o.case.expected for o in outcomes} == {MEETS, PARTIAL, NO}
    assert {resume.job_language for resume in RESUMES} == {"es", "en"}


def test_recruiters_corrections_join_the_set(model):
    correction = {
        "requirement": {"text": "Kubernetes in production", "kind": "must"},
        "job_language": "en",
        "resume_language": "en",
        "passages": [
            {"section": "experience", "text": "Ran our EKS clusters in production.", "periods": []}
        ],
        "suggested": "partial",
        "decided": "meets",
    }
    [extra] = run.evaluate(model.encode, [correction])[-1:]
    assert extra.source == "correction 1"
    assert extra.case.expected == MEETS
    assert extra.got == MEETS
