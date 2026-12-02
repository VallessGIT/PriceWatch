from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [('prices', '0015_shop')]
    operations = [
        migrations.RemoveField(model_name='product', name='image'),
        migrations.RemoveField(model_name='product', name='image_downloaded_source'),
        migrations.RemoveField(model_name='product', name='image_error'),
        migrations.RemoveField(model_name='product', name='image_attempts'),
        migrations.RemoveField(model_name='product', name='image_last_attempt'),
        migrations.RemoveField(model_name='product', name='image_retry_at'),
    ]
