from django.apps import AppConfig


class LedgerConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'ledger'
    verbose_name = 'Financial Ledger'

    def ready(self):
        # Register cache-invalidation signal handlers.
        from . import signals  # noqa: F401
