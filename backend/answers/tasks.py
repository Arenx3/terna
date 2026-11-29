from celery import shared_task

from answers import media


@shared_task(ignore_result=True)
def abort_stale_recording_uploads() -> int:
    """Hourly: drop the parts of recording uploads that can't resume any more, so none
    lives past a day."""
    return media.abort_stale_uploads()
