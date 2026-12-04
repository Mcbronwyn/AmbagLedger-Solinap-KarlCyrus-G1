from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver

from .models import ExpenseCategory
from .services import invalidate_expense_categories_cache


@receiver(post_save, sender=ExpenseCategory)
@receiver(post_delete, sender=ExpenseCategory)
def clear_expense_categories_cache(sender, **kwargs):
    """Drop the cached category list whenever a category is added, edited, or removed."""
    invalidate_expense_categories_cache()
