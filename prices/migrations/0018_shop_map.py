from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('prices', '0017_merge_photo_links_and_coordinates')]
    operations = [
        migrations.AddField(
            model_name='shop',
            name='coordinates',
            field=models.JSONField(blank=True, null=True),
        ),
        migrations.CreateModel(
            name='DirectorySync',
            fields=[
                (
                    'id',
                    models.BigAutoField(
                        auto_created=True, primary_key=True, serialize=False, verbose_name='ID'
                    ),
                ),
                ('pending', models.BooleanField(default=False)),
                ('failed', models.BooleanField(default=False)),
            ],
        ),
    ]
