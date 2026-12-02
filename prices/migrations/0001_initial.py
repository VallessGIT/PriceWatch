import django.core.validators
import django.db.models.deletion
import django.utils.timezone
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    initial = True

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='City',
            fields=[
                (
                    'id',
                    models.BigAutoField(
                        auto_created=True, primary_key=True, serialize=False, verbose_name='ID'
                    ),
                ),
                ('name', models.CharField(max_length=120, unique=True, verbose_name='Название')),
            ],
            options={
                'verbose_name': 'город',
                'verbose_name_plural': 'города',
                'ordering': ['name'],
            },
        ),
        migrations.CreateModel(
            name='Product',
            fields=[
                (
                    'id',
                    models.BigAutoField(
                        auto_created=True, primary_key=True, serialize=False, verbose_name='ID'
                    ),
                ),
                (
                    'source_id',
                    models.CharField(max_length=64, unique=True, verbose_name='ID в источнике'),
                ),
                ('url', models.URLField(max_length=600, verbose_name='Ссылка на источник')),
                ('name', models.CharField(max_length=500, verbose_name='Название')),
                ('search_name', models.CharField(db_index=True, editable=False, max_length=500)),
                (
                    'category',
                    models.CharField(blank=True, max_length=500, verbose_name='Категория'),
                ),
                ('description', models.TextField(blank=True, verbose_name='Описание')),
                (
                    'attributes',
                    models.JSONField(blank=True, default=dict, verbose_name='Характеристики'),
                ),
            ],
            options={
                'verbose_name': 'товар',
                'verbose_name_plural': 'товары',
                'ordering': ['name'],
            },
        ),
        migrations.CreateModel(
            name='CollectionPoint',
            fields=[
                (
                    'id',
                    models.BigAutoField(
                        auto_created=True, primary_key=True, serialize=False, verbose_name='ID'
                    ),
                ),
                ('name', models.CharField(max_length=200, verbose_name='Название точки')),
                (
                    'address',
                    models.CharField(
                        blank=True, max_length=300, verbose_name='Адрес / контекст источника'
                    ),
                ),
                (
                    'fulfillment',
                    models.CharField(
                        choices=[
                            ('unknown', 'Не подтвержден'),
                            ('delivery', 'Доставка'),
                            ('pickup', 'Самовывоз'),
                        ],
                        default='unknown',
                        max_length=12,
                        verbose_name='Способ получения',
                    ),
                ),
                (
                    'context_confirmed',
                    models.BooleanField(default=False, verbose_name='Контекст подтвержден'),
                ),
                ('enabled', models.BooleanField(default=True, verbose_name='Подключена')),
                (
                    'category_url',
                    models.URLField(
                        default='https://www.perekrestok.ru/catalog/zavtrak--268C45730',
                        max_length=600,
                        verbose_name='Категория источника',
                    ),
                ),
                (
                    'transport',
                    models.CharField(
                        choices=[
                            ('http', 'HTTP + BeautifulSoup'),
                            ('selenium', 'Selenium + BeautifulSoup'),
                        ],
                        default='http',
                        max_length=12,
                        verbose_name='Способ сбора',
                    ),
                ),
                (
                    'context_marker',
                    models.CharField(
                        blank=True,
                        help_text='Для подтвержденной точки обязателен. Проверяется при каждом сборе.',
                        max_length=300,
                        verbose_name='Текст адреса в странице для проверки',
                    ),
                ),
                (
                    'product_limit',
                    models.PositiveSmallIntegerField(
                        default=30,
                        validators=[django.core.validators.MinValueValidator(1)],
                        verbose_name='Лимит товаров',
                    ),
                ),
                ('updated_at', models.DateTimeField(auto_now=True, verbose_name='Изменена')),
                (
                    'city',
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        to='prices.city',
                        verbose_name='Город',
                    ),
                ),
            ],
            options={
                'verbose_name': 'точка сбора',
                'verbose_name_plural': 'точки сбора',
                'ordering': ['city__name', 'name'],
            },
        ),
        migrations.CreateModel(
            name='CollectionRun',
            fields=[
                (
                    'id',
                    models.BigAutoField(
                        auto_created=True, primary_key=True, serialize=False, verbose_name='ID'
                    ),
                ),
                (
                    'trigger',
                    models.CharField(
                        choices=[
                            ('manual', 'Вручную'),
                            ('schedule', 'По расписанию'),
                            ('import', 'Импорт выгрузки'),
                        ],
                        default='manual',
                        max_length=12,
                        verbose_name='Причина',
                    ),
                ),
                (
                    'status',
                    models.CharField(
                        choices=[
                            ('queued', 'В очереди'),
                            ('running', 'Выполняется'),
                            ('success', 'Завершено'),
                            ('failed', 'Ошибка'),
                        ],
                        default='queued',
                        max_length=12,
                        verbose_name='Статус',
                    ),
                ),
                (
                    'requested_at',
                    models.DateTimeField(
                        default=django.utils.timezone.now, verbose_name='Запрошено'
                    ),
                ),
                ('started_at', models.DateTimeField(blank=True, null=True, verbose_name='Начало')),
                ('finished_at', models.DateTimeField(blank=True, null=True, verbose_name='Конец')),
                ('product_count', models.PositiveIntegerField(default=0, verbose_name='Товаров')),
                ('error', models.TextField(blank=True, verbose_name='Ошибка')),
                (
                    'input_digest',
                    models.CharField(blank=True, max_length=64, verbose_name='SHA256 выгрузки'),
                ),
                (
                    'source_label',
                    models.CharField(blank=True, max_length=500, verbose_name='Источник данных'),
                ),
                (
                    'context_snapshot',
                    models.JSONField(blank=True, default=dict, verbose_name='Контекст при сборе'),
                ),
                (
                    'point',
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name='runs',
                        to='prices.collectionpoint',
                        verbose_name='Точка',
                    ),
                ),
                (
                    'requested_by',
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        to=settings.AUTH_USER_MODEL,
                        verbose_name='Запросил',
                    ),
                ),
            ],
            options={
                'verbose_name': 'запуск сбора',
                'verbose_name_plural': 'журнал сбора',
                'ordering': ['-requested_at', '-pk'],
            },
        ),
        migrations.CreateModel(
            name='CollectionSchedule',
            fields=[
                (
                    'id',
                    models.BigAutoField(
                        auto_created=True, primary_key=True, serialize=False, verbose_name='ID'
                    ),
                ),
                ('enabled', models.BooleanField(default=False, verbose_name='Включено')),
                (
                    'kind',
                    models.CharField(
                        choices=[('interval', 'Интервал'), ('daily', 'Ежедневно')],
                        default='interval',
                        max_length=12,
                        verbose_name='Режим',
                    ),
                ),
                (
                    'interval_minutes',
                    models.PositiveIntegerField(
                        default=360,
                        validators=[django.core.validators.MinValueValidator(1)],
                        verbose_name='Интервал, минут',
                    ),
                ),
                (
                    'daily_time',
                    models.TimeField(default='09:00', verbose_name='Время Europe/Moscow'),
                ),
                (
                    'next_run_at',
                    models.DateTimeField(blank=True, null=True, verbose_name='Следующий запуск'),
                ),
                (
                    'point',
                    models.OneToOneField(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name='schedule',
                        to='prices.collectionpoint',
                        verbose_name='Точка',
                    ),
                ),
            ],
            options={
                'verbose_name': 'расписание',
                'verbose_name_plural': 'расписания',
            },
        ),
        migrations.CreateModel(
            name='PriceObservation',
            fields=[
                (
                    'id',
                    models.BigAutoField(
                        auto_created=True, primary_key=True, serialize=False, verbose_name='ID'
                    ),
                ),
                (
                    'observed_at',
                    models.DateTimeField(
                        default=django.utils.timezone.now, verbose_name='Время наблюдения'
                    ),
                ),
                (
                    'price',
                    models.DecimalField(
                        blank=True,
                        decimal_places=2,
                        max_digits=12,
                        null=True,
                        verbose_name='Цена, ₽',
                    ),
                ),
                (
                    'old_price',
                    models.DecimalField(
                        blank=True,
                        decimal_places=2,
                        max_digits=12,
                        null=True,
                        verbose_name='Зачеркнутая цена, ₽',
                    ),
                ),
                (
                    'unit',
                    models.CharField(
                        default='не указана', max_length=80, verbose_name='Единица цены'
                    ),
                ),
                (
                    'unit_price',
                    models.CharField(
                        blank=True, max_length=200, verbose_name='Цена за единицу из источника'
                    ),
                ),
                (
                    'package',
                    models.CharField(blank=True, max_length=200, verbose_name='Упаковка / вес'),
                ),
                (
                    'promotion',
                    models.CharField(blank=True, max_length=500, verbose_name='Условия акции'),
                ),
                ('conditional', models.BooleanField(default=False, verbose_name='Условная цена')),
                ('available', models.BooleanField(default=True, verbose_name='В наличии')),
                (
                    'timestamp_origin',
                    models.CharField(
                        default='collection', max_length=30, verbose_name='Происхождение времени'
                    ),
                ),
                (
                    'point',
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name='observations',
                        to='prices.collectionpoint',
                        verbose_name='Точка',
                    ),
                ),
                (
                    'run',
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name='observations',
                        to='prices.collectionrun',
                        verbose_name='Сбор',
                    ),
                ),
                (
                    'product',
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name='observations',
                        to='prices.product',
                        verbose_name='Товар',
                    ),
                ),
            ],
            options={
                'verbose_name': 'наблюдение цены',
                'verbose_name_plural': 'история цен',
                'ordering': ['-observed_at', '-pk'],
            },
        ),
        migrations.AddConstraint(
            model_name='collectionrun',
            constraint=models.UniqueConstraint(
                condition=models.Q(('status__in', ['queued', 'running'])),
                fields=('point',),
                name='one_active_run_per_point',
            ),
        ),
        migrations.AddIndex(
            model_name='priceobservation',
            index=models.Index(
                fields=['point', 'product', '-observed_at'], name='prices_pric_point_i_417284_idx'
            ),
        ),
        migrations.AddConstraint(
            model_name='priceobservation',
            constraint=models.UniqueConstraint(
                fields=('run', 'product', 'unit', 'package', 'conditional', 'promotion'),
                name='one_observation_per_run_series',
            ),
        ),
        migrations.AddConstraint(
            model_name='priceobservation',
            constraint=models.CheckConstraint(
                condition=models.Q(('price__isnull', True), ('price__gt', 0), _connector='OR'),
                name='price_positive_or_missing',
            ),
        ),
        migrations.AddConstraint(
            model_name='priceobservation',
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ('old_price__isnull', True), ('old_price__gt', 0), _connector='OR'
                ),
                name='old_price_positive_or_missing',
            ),
        ),
    ]
