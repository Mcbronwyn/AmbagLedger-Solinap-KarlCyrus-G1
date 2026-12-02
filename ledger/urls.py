from django.urls import path
from . import views

app_name = 'ledger'

urlpatterns = [
    # Treasurer: Collection Drives (F-04)
    path('sections/<int:section_id>/drives/', views.drive_list, name='drive_list'),
    path('sections/<int:section_id>/drives/create/', views.drive_create, name='drive_create'),
    path('drives/<int:drive_id>/', views.drive_detail, name='drive_detail'),
    path('drives/<int:drive_id>/edit/', views.drive_update, name='drive_update'),
    path('drives/<int:drive_id>/toggle-status/', views.drive_toggle_status, name='drive_toggle_status'),
    path('drives/<int:drive_id>/delete/', views.drive_delete, name='drive_delete'),

    # Treasurer: Cash Payments & Voids (F-05 & F-06)
    path('drives/<int:drive_id>/payments/log/', views.payment_create, name='payment_create'),
    path('payments/<int:payment_id>/edit/', views.payment_update, name='payment_update'),
    path('payments/<int:payment_id>/void/', views.payment_void, name='payment_void'),

    # Treasurer: Disbursements & Categories (F-07 & F-08)
    path('drives/<int:drive_id>/disbursements/log/', views.disbursement_create, name='disbursement_create'),
    path('disbursements/<int:disbursement_id>/edit/', views.disbursement_update, name='disbursement_update'),
    path('disbursements/<int:disbursement_id>/delete/', views.disbursement_delete, name='disbursement_delete'),
    path('categories/', views.category_list_create, name='category_list'),

    # Shared Authorized Receipt Image Vault Endpoint (F-08)
    path('disbursements/<int:disbursement_id>/receipt/', views.disbursement_receipt_image, name='disbursement_receipt'),

    # Treasurer: Financial Ledger Summary & CSV Export (F-10)
    path('sections/<int:section_id>/report/', views.section_financial_report, name='section_report'),
    path('sections/<int:section_id>/report/export/', views.section_financial_report_csv, name='section_report_csv'),

    # Member: Transparency Dashboard & Personal Payment History (F-09)
    path('my/drives/<int:drive_id>/', views.member_drive_detail, name='member_drive_detail'),
    path('my/payments/', views.member_payment_history, name='member_payment_history'),
]
