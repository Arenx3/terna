from django.apps import AppConfig


class AnalyticsConfig(AppConfig):
    name = "analytics"

    def ready(self) -> None:
        # Through the outbox: every event that moves a candidate updates the tables
        # analytics read, so a visit never recomputes the history.
        from analytics import projection
        from events import dispatch

        if projection.on_event not in dispatch.CONSUMERS:
            dispatch.CONSUMERS.append(projection.on_event)
