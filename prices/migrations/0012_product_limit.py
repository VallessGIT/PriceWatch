import django.core.validators
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('prices', '0011_product_image_attempts_and_more'),
    ]

    operations = [
        migrations.AlterField(
            model_name='collectionpoint',
            name='product_limit',
            field=models.PositiveIntegerField(
                default=30,
                validators=[django.core.validators.MinValueValidator(1)],
                verbose_name='Лимит товаров',
            ),
        ),
    ]
