from django.apps import AppConfig


class InterviewsConfig(AppConfig):
    name = "interviews"

    def ready(self) -> None:
        # Interviewers' calendars follow each interview, through the outbox.
        from events import dispatch
        from interviews import services

        if services.on_event not in dispatch.CONSUMERS:
            dispatch.CONSUMERS.append(services.on_event)
