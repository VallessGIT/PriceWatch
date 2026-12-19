import json

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import Q
from django.utils import timezone


class City(models.Model):
    name = models.CharField('Название', max_length=120, unique=True)

    class Meta:
        verbose_name = 'город'
        verbose_name_plural = 'города'
        ordering = ['name']

    def __str__(self):
        return self.name


class DirectorySync(models.Model):
    pending = models.BooleanField(default=False)
    failed = models.BooleanField(default=False)


class Shop(models.Model):
    page_id = models.PositiveIntegerField(primary_key=True)
    city = models.CharField(max_length=120)
    address = models.CharField(max_length=300)
    name = models.CharField(max_length=200)
    store_id = models.CharField(max_length=100, blank=True)
    coordinates = models.JSONField(null=True, blank=True)
    synced_at = models.DateTimeField(null=True)

    class Meta:
        ordering = ['city', 'address']

    @classmethod
    def directory(cls):
        # В старых базах у предустановленных адресов нет времени синхронизации.
        return cls.objects.filter(synced_at__isnull=False)

    @property
    def url(self):
        return f'https://www.perekrestok.ru/shops/shop/{self.page_id}'

    def __str__(self):
        return self.address if self.city in self.address else f'{self.city}, {self.address}'

    def point_defaults(self):
        city, _ = City.objects.get_or_create(name=self.city)
        return dict(
            city=city,
            name=self.name,
            address=self.address,
            context_marker=self.address,
            context_confirmed=True,
            fulfillment='retail',
            source_store_id=self.store_id,
            coordinates=self.coordinates,
        )


class CollectionPoint(models.Model):
    IMPORT_NAME = 'Выгрузка: точка не подтверждена'

    class Transport(models.TextChoices):
        HTTP = 'http', 'HTTP + BeautifulSoup'
        SELENIUM = 'selenium', 'Selenium + BeautifulSoup'
        BROWSER_API = 'browser_api', 'Selenium + parser/API'

    class Fulfillment(models.TextChoices):
        UNKNOWN = 'unknown', 'Не подтвержден'
        DELIVERY = 'delivery', 'Доставка'
        PICKUP = 'pickup', 'Самовывоз'
        RETAIL = 'retail', 'В магазине'

    name = models.CharField('Название точки', max_length=200)
    city = models.ForeignKey(
        City, verbose_name='Город', null=True, blank=True, on_delete=models.PROTECT
    )
    address = models.CharField('Адрес / контекст источника', max_length=300, blank=True)
    fulfillment = models.CharField(
        'Способ получения', max_length=12, choices=Fulfillment.choices, default=Fulfillment.UNKNOWN
    )
    context_confirmed = models.BooleanField('Контекст подтвержден', default=False)
    enabled = models.BooleanField('Подключена', default=True)
    is_demo = models.BooleanField('Демонстрационные данные', default=False, editable=False)
    category_url = models.URLField(
        'Категория источника',
        max_length=600,
        default='https://www.perekrestok.ru/catalog/zavtrak--268C45730',
    )
    transport = models.CharField(
        'Способ сбора', max_length=12, choices=Transport.choices, default=Transport.HTTP
    )
    context_marker = models.CharField(
        'Текст адреса в странице для проверки',
        max_length=300,
        blank=True,
        help_text='Для подтвержденной точки обязателен. Проверяется при каждом сборе.',
    )
    source_store_id = models.CharField('ID магазина источника', max_length=100, blank=True)
    coordinates = models.JSONField('Координаты поиска магазина', null=True, blank=True)
    updated_at = models.DateTimeField('Изменена', auto_now=True)

    class Meta:
        verbose_name = 'точка сбора'
        verbose_name_plural = 'точки сбора'
        ordering = ['city__name', 'name']

    def clean(self):
        from .scraping import validate_source_url

        try:
            validate_source_url(self.category_url)
        except ValueError as error:
            raise ValidationError({'category_url': str(error)}) from error
        if self.context_confirmed and (
            not self.city_id
            or not self.context_marker
            or self.fulfillment == self.Fulfillment.UNKNOWN
        ):
            raise ValidationError(
                'Для подтвержденного контекста укажите город, способ получения и проверяемый текст адреса.'
            )
        if self.transport == self.Transport.BROWSER_API:
            import re

            by_location = (
                self.coordinates
                and self.source_store_id
                and self.category_url == 'https://www.perekrestok.ru/catalog/'
            )
            if (
                not by_location
                and not re.fullmatch(
                    r'https://www\.perekrestok\.ru/shops/shop/\d+/?', self.category_url
                )
                or self.fulfillment != 'retail'
            ):
                raise ValidationError(
                    'Браузерный сбор поддерживает публичную страницу конкретного магазина и режим «В магазине».'
                )
            if not self.context_confirmed or not self.address:
                raise ValidationError('Не удалось определить адрес магазина.')
            if self.source_store_id and not re.fullmatch(r'[0-9]+|B[0-9]{3}', self.source_store_id):
                raise ValidationError('Некорректный код магазина.')
        if self.pk and self.observations.exists():
            previous = type(self).objects.get(pk=self.pk)
            if any(
                getattr(previous, key) != getattr(self, key)
                for key in (
                    'city_id',
                    'address',
                    'fulfillment',
                    'context_confirmed',
                    'context_marker',
                    'source_store_id',
                    'is_demo',
                )
            ):
                raise ValidationError(
                    'У точки уже есть история. Для другого адреса или контекста создайте новую точку.'
                )

    @property
    def store_label(self):
        if self.transport == self.Transport.BROWSER_API and self.address:
            if self.city_id and self.city.name not in self.address:
                return f'{self.city.name}, {self.address}'
            return self.address
        return str(self)

    def __str__(self):
        return (
            'Демо'
            if self.is_demo
            else f'{self.city.name + ": " if self.city_id else ""}{self.name}'
        )


class Product(models.Model):
    source_id = models.CharField('ID в источнике', max_length=64, unique=True)
    url = models.URLField('Ссылка на источник', max_length=600)
    name = models.CharField('Название', max_length=500)
    search_name = models.CharField(max_length=500, editable=False, db_index=True)
    category = models.CharField('Категория', max_length=500, blank=True)
    description = models.TextField('Описание', blank=True)
    attributes = models.JSONField('Характеристики', default=dict, blank=True)
    image_source = models.URLField('Источник фото', max_length=1000, blank=True)

    @property
    def photo_url(self):
        from django.templatetags.static import static

        from .scraping import cdn_url

        return cdn_url(self.image_source) or static('prices/product-placeholder.svg')

    class Meta:
        verbose_name = 'товар'
        verbose_name_plural = 'товары'
        ordering = ['name']

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        self.search_name = self.name.casefold()
        if kwargs.get('update_fields') is not None:
            kwargs['update_fields'] = set(kwargs['update_fields']) | {'search_name'}
        super().save(*args, **kwargs)


class CollectionRun(models.Model):
    class Status(models.TextChoices):
        QUEUED = 'queued', 'В очереди'
        RUNNING = 'running', 'Выполняется'
        SUCCESS = 'success', 'Завершено'
        PARTIAL = 'partial', 'Собрано частично'
        FAILED = 'failed', 'Ошибка'

    class Trigger(models.TextChoices):
        MANUAL = 'manual', 'Вручную'
        SCHEDULE = 'schedule', 'По расписанию'
        IMPORT = 'import', 'Импорт выгрузки'
        DEMO = 'demo', 'Демонстрационные данные'

    point = models.ForeignKey(
        CollectionPoint, verbose_name='Точка', on_delete=models.PROTECT, related_name='runs'
    )
    trigger = models.CharField(
        'Причина', max_length=12, choices=Trigger.choices, default=Trigger.MANUAL
    )
    status = models.CharField(
        'Статус', max_length=12, choices=Status.choices, default=Status.QUEUED
    )
    requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name='Запросил',
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
    )
    requested_at = models.DateTimeField('Запрошено', default=timezone.now)
    started_at = models.DateTimeField('Начало', null=True, blank=True)
    finished_at = models.DateTimeField('Конец', null=True, blank=True)
    product_count = models.PositiveIntegerField('Товаров', default=0)
    error = models.TextField('Ошибка', blank=True)
    input_digest = models.CharField('SHA256 выгрузки', max_length=64, blank=True)
    source_label = models.CharField('Источник данных', max_length=500, blank=True)
    context_snapshot = models.JSONField('Контекст при сборе', default=dict, blank=True)

    class Meta:
        verbose_name = 'запуск сбора'
        verbose_name_plural = 'журнал сбора'
        ordering = ['-requested_at', '-pk']
        constraints = [
            models.UniqueConstraint(
                fields=['point'],
                condition=Q(status__in=['queued', 'running']),
                name='one_active_run_per_point',
            )
        ]

    def __str__(self):
        return f'#{self.pk} {self.point}: {self.get_status_display()}'


class PriceObservation(models.Model):
    product = models.ForeignKey(
        Product, verbose_name='Товар', on_delete=models.PROTECT, related_name='observations'
    )
    point = models.ForeignKey(
        CollectionPoint, verbose_name='Точка', on_delete=models.PROTECT, related_name='observations'
    )
    run = models.ForeignKey(
        CollectionRun, verbose_name='Сбор', on_delete=models.PROTECT, related_name='observations'
    )
    observed_at = models.DateTimeField('Время наблюдения', default=timezone.now)
    price = models.DecimalField('Цена, ₽', max_digits=12, decimal_places=2, null=True, blank=True)
    old_price = models.DecimalField(
        'Зачеркнутая цена, ₽', max_digits=12, decimal_places=2, null=True, blank=True
    )
    unit = models.CharField('Единица цены', max_length=80, default='не указана')
    unit_price = models.CharField('Цена за единицу из источника', max_length=200, blank=True)
    package = models.CharField('Упаковка / вес', max_length=200, blank=True)
    promotion = models.CharField('Условия акции', max_length=500, blank=True)
    conditional = models.BooleanField('Условная цена', default=False)
    available = models.BooleanField('В наличии', default=True)
    timestamp_origin = models.CharField(
        'Происхождение времени', max_length=30, default='collection'
    )
    quality_note = models.CharField('Проверка данных', max_length=300, blank=True)
    correction = models.JSONField(
        'Исходные значения и причина исправления', default=dict, blank=True
    )
    source_details = models.JSONField('Данные цены из источника', default=dict, blank=True)

    @property
    def promotion_label(self):
        if not self.promotion.startswith(('{', '[')):
            return self.promotion
        try:
            offer = json.loads(self.promotion)['n_plus_m']
            paid, extra = int(offer['units_to_activate']), int(offer['units_to_add'])
            if paid > 0 and extra > 0:
                return f'Акция {paid}+{extra}'
        except (ValueError, KeyError, TypeError):
            pass
        return 'Акция'

    def save(self, *args, **kwargs):
        from .scraping import price_quality

        self.quality_note = price_quality(self.price, self.unit_price)
        super().save(*args, **kwargs)

    class Meta:
        verbose_name = 'наблюдение цены'
        verbose_name_plural = 'история цен'
        ordering = ['-observed_at', '-pk']
        indexes = [models.Index(fields=['point', 'product', '-observed_at'])]
        constraints = [
            models.UniqueConstraint(
                fields=['run', 'product', 'unit', 'package', 'conditional', 'promotion'],
                name='one_observation_per_run_series',
            ),
            models.CheckConstraint(
                condition=Q(price__isnull=True) | Q(price__gt=0), name='price_positive_or_missing'
            ),
            models.CheckConstraint(
                condition=Q(old_price__isnull=True) | Q(old_price__gt=0),
                name='old_price_positive_or_missing',
            ),
        ]


class CollectionSchedule(models.Model):
    class Kind(models.TextChoices):
        INTERVAL = 'interval', 'Интервал'
        DAILY = 'daily', 'Ежедневно'

    point = models.OneToOneField(
        CollectionPoint, verbose_name='Точка', on_delete=models.CASCADE, related_name='schedule'
    )
    enabled = models.BooleanField('Включено', default=False)
    kind = models.CharField('Режим', max_length=12, choices=Kind.choices, default=Kind.INTERVAL)
    interval_minutes = models.PositiveIntegerField(
        'Интервал, минут', default=360, validators=[MinValueValidator(1)]
    )
    daily_time = models.TimeField('Время Europe/Moscow', default='09:00')
    next_run_at = models.DateTimeField('Следующий запуск', null=True, blank=True)
    ends_at = models.DateTimeField('Отключить после', null=True, blank=True)

    class Meta:
        verbose_name = 'расписание'
        verbose_name_plural = 'расписания'

    def __str__(self):
        return str(self.point)
