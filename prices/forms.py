from django import forms

from .models import CollectionPoint, CollectionSchedule, Shop


class StoreSelect(forms.Select):
    def create_option(self, *args, **kwargs):
        option = super().create_option(*args, **kwargs)
        if option['value']:
            option['attrs']['data-city'] = option['value'].instance.city
        return option


def store_field():
    return forms.ModelChoiceField(
        label='Адрес магазина',
        queryset=Shop.directory(),
        widget=StoreSelect,
        empty_label='Выберите магазин',
        help_text='Все товары и категории каталога.',
    )


class StoreForm(forms.ModelForm):
    store = store_field()

    class Meta:
        model = CollectionPoint
        fields = ['store']

    def clean_store(self):
        shop = self.cleaned_data['store']
        self.instance.category_url = shop.url
        self.instance.transport = 'browser_api'
        for key, value in shop.point_defaults().items():
            setattr(self.instance, key, value)
        return shop


class ScheduleForm(forms.ModelForm):
    ends_at = forms.DateTimeField(
        label='Отключить после',
        required=False,
        input_formats=['%Y-%m-%dT%H:%M:%S', '%Y-%m-%dT%H:%M'],
        widget=forms.DateTimeInput(
            format='%Y-%m-%dT%H:%M:%S', attrs={'type': 'datetime-local', 'step': 1}
        ),
    )
    interval = forms.IntegerField(label='Интервал', min_value=1, initial=6)
    interval_unit = forms.ChoiceField(
        label='Единица', choices=[('minutes', 'минут'), ('hours', 'часов')], initial='hours'
    )

    class Meta:
        model = CollectionSchedule
        fields = ['point', 'kind', 'daily_time', 'enabled', 'ends_at']
        widgets = {
            'kind': forms.RadioSelect,
            'enabled': forms.CheckboxInput(attrs={'role': 'switch'}),
            'daily_time': forms.TimeInput(format='%H:%M', attrs={'type': 'time'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if 'point' in self.fields:
            field = self.fields['point']
            field.queryset = CollectionPoint.objects.filter(
                is_demo=False, enabled=True, transport='browser_api', schedule__isnull=True
            )
            if self.instance.pk:
                field.queryset |= CollectionPoint.objects.filter(
                    pk=self.instance.point_id, is_demo=False
                )
            field.queryset = field.queryset.select_related('city')
            field.label_from_instance = lambda point: point.store_label
        value = self.instance.interval_minutes
        self.fields['interval'].initial = value // 60 if value % 60 == 0 else value
        self.fields['interval_unit'].initial = 'hours' if value % 60 == 0 else 'minutes'
        if self.is_bound:
            daily = self.data.get(self.add_prefix('kind')) == CollectionSchedule.Kind.DAILY
            self.fields['daily_time'].disabled = not daily
            self.fields['interval'].disabled = self.fields['interval_unit'].disabled = daily

    def clean_ends_at(self):
        value = self.cleaned_data['ends_at']
        original = self.instance.ends_at
        if value and original and value == original.replace(microsecond=0):
            return original
        return value

    def clean(self):
        data = super().clean()
        if data.get('kind') == CollectionSchedule.Kind.INTERVAL and data.get('interval'):
            minutes = data['interval'] * (60 if data.get('interval_unit') == 'hours' else 1)
            if minutes > 525600:
                self.add_error('interval', 'Интервал не должен превышать год.')
            self.instance.interval_minutes = minutes
        return data


class StoreScheduleForm(ScheduleForm):
    store = store_field()

    class Meta(ScheduleForm.Meta):
        fields = ['store', 'kind', 'daily_time', 'enabled', 'ends_at']

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk:
            self.initial['store'] = self.instance.point.category_url.rstrip('/').split('/')[-1]

    def clean_store(self):
        shop = self.cleaned_data['store']
        point = CollectionPoint.objects.filter(
            category_url=shop.url, transport='browser_api', is_demo=False
        ).first()
        if point and point.pk == self.instance.point_id:
            return shop
        if point and not point.enabled:
            raise forms.ValidationError('Сначала включите магазин в разделе «Точки сбора».')
        if point and hasattr(point, 'schedule'):
            raise forms.ValidationError(
                'У магазина уже есть расписание. Откройте его для изменения.'
            )
        return shop

    def save(self, commit=True):
        shop = self.cleaned_data['store']
        self.instance.point, _ = CollectionPoint.objects.get_or_create(
            category_url=shop.url,
            transport='browser_api',
            is_demo=False,
            defaults=shop.point_defaults(),
        )
        return super().save(commit=commit)
