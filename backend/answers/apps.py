from django.apps import AppConfig


class AnswersConfig(AppConfig):
    name = "answers"

    def ready(self) -> None:
        # Entering a stage that invites to answer sends the link, through the outbox.
        from answers import services
        from events import dispatch

        if services.on_event not in dispatch.CONSUMERS:
            dispatch.CONSUMERS.append(services.on_event)
