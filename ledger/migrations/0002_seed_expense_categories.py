from django.db import migrations


DEFAULT_CATEGORIES = [
    ('Laboratory Supplies', 'Shared laboratory manuals, electronic components, and lab consumables.'),
    ('Instructional Tokens', 'Appreciation tokens and gifts for faculty, speakers, and panelists.'),
    ('Printing & Photocopy', 'Bulk printing, binding, and photocopying of academic handouts.'),
    ('Project Materials', 'Shared prototyping, presentation, and capstone project supplies.'),
    ('Class Events', 'Class gatherings, celebrations, and approved student organization activities.'),
    ('Miscellaneous', 'Other approved class fund expenses with valid receipt proof.'),
]


def seed_categories(apps, schema_editor):
    ExpenseCategory = apps.get_model('ledger', 'ExpenseCategory')
    for name, description in DEFAULT_CATEGORIES:
        ExpenseCategory.objects.get_or_create(
            name=name,
            defaults={'description': description},
        )


def unseed_categories(apps, schema_editor):
    # Keep categories intact on reverse if referenced; only remove unreferenced defaults
    pass


class Migration(migrations.Migration):

    dependencies = [
        ('ledger', '0001_initial'),
    ]

    operations = [
        migrations.RunPython(seed_categories, unseed_categories),
    ]
