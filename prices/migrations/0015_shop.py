from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('prices', '0014_store_catalog')]
    operations = [
        migrations.CreateModel(
            name='Shop',
            fields=[
                ('page_id', models.PositiveIntegerField(primary_key=True, serialize=False)),
                ('city', models.CharField(max_length=120)),
                ('address', models.CharField(max_length=300)),
                ('name', models.CharField(max_length=200)),
                ('store_id', models.CharField(max_length=100, blank=True)),
                ('synced_at', models.DateTimeField(null=True)),
            ],
            options={'ordering': ['city', 'address']},
        ),
    ]
