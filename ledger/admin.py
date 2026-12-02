from django.contrib import admin
from .models import CollectionDrive, Disbursement, ExpenseCategory, Payment


@admin.register(CollectionDrive)
class CollectionDriveAdmin(admin.ModelAdmin):
    list_display = ('drive_id', 'title', 'section', 'target_amount', 'deadline', 'status', 'created_at')
    list_filter = ('status', 'section')
    search_fields = ('title', 'purpose', 'section__section_name')
    readonly_fields = ('created_at',)


@admin.register(Payment)
class PaymentAdmin(admin.ModelAdmin):
    list_display = ('payment_id', 'drive', 'membership', 'amount_paid', 'status', 'payment_date')
    list_filter = ('status', 'drive')
    search_fields = ('membership__user__full_name', 'membership__student_id_number', 'drive__title', 'notes')
    readonly_fields = ('payment_date',)


@admin.register(ExpenseCategory)
class ExpenseCategoryAdmin(admin.ModelAdmin):
    list_display = ('category_id', 'name', 'description', 'created_at')
    search_fields = ('name', 'description')
    readonly_fields = ('created_at',)


@admin.register(Disbursement)
class DisbursementAdmin(admin.ModelAdmin):
    list_display = ('disbursement_id', 'title', 'drive', 'category', 'vendor_name', 'amount_spent', 'disbursement_date')
    list_filter = ('category', 'drive')
    search_fields = ('title', 'vendor_name', 'drive__title', 'notes')
    readonly_fields = ('created_at', 'receipt_image', 'receipt_content_type')
    exclude = ('receipt_image_data',)
