from django.contrib import admin, messages
from django.core.exceptions import PermissionDenied
from django.http import HttpResponseBadRequest, HttpResponseNotAllowed
from django.shortcuts import get_object_or_404, redirect
from django.urls import path, reverse

from .forms import ScheduleForm, StoreForm, StoreScheduleForm
from .models import (
    City,
    CollectionPoint,
    CollectionRun,
    CollectionSchedule,
    DirectorySync,
    PriceObservation,
    Product,
    Shop,
)
from .services import enqueue


def collection_controls(request, point):
    allowed = bool(
        point
        and point.enabled
        and not point.is_demo
        and point.transport == CollectionPoint.Transport.BROWSER_API
        and request.user.has_perms(['prices.change_collectionpoint', 'prices.add_collectionrun'])
        and not point.runs.filter(trigger='import').exists()
    )
    return {
        'can_collect': allowed,
        'collection_active': allowed
        and point.runs.filter(status__in=['queued', 'running']).exists(),
    }


@admin.register(City)
class CityAdmin(admin.ModelAdmin):
    search_fields = ['name']


@admin.register(CollectionPoint)
class CollectionPointAdmin(admin.ModelAdmin):
    list_display = ['name', 'address', 'enabled']
    list_filter = ['enabled', 'city']
    search_fields = ['name', 'address']
    fields = ['store_label', 'enabled']
    readonly_fields = ['store_label']

    @admin.display(description='Адрес магазина')
    def store_label(self, obj):
        return obj.store_label

    def get_fields(self, request, obj=None):
        return self.fields if obj else ['store']

    def get_form(self, request, obj=None, **kwargs):
        if obj is None:
            kwargs['form'] = StoreForm
        return super().get_form(request, obj, **kwargs)

    def add_view(self, request, form_url='', extra_context=None):
        key = request.POST.get('store')
        if key and key.isdecimal() and len(key) <= 9 and self.has_add_permission(request):
            existing = CollectionPoint.objects.filter(
                category_url=Shop(page_id=int(key)).url, is_demo=False, transport='browser_api'
            ).first()
            if existing:
                if not self.has_view_or_change_permission(request, existing):
                    raise PermissionDenied
                self.message_user(request, 'Этот магазин уже добавлен.')
                return redirect('admin:prices_collectionpoint_change', existing.pk)
        return super().add_view(request, form_url, extra_context)

    def response_add(self, request, obj, post_url_continue=None):
        if request.user.has_perm('prices.add_collectionschedule'):
            return redirect(
                reverse('admin:prices_collectionschedule_add')
                + f'?store={obj.category_url.rsplit("/", 1)[-1]}'
            )
        return super().response_add(request, obj, post_url_continue)

    def sync_view(self, request):
        if request.method != 'POST':
            return HttpResponseNotAllowed(['POST'])
        if not self.has_change_permission(request):
            raise PermissionDenied
        if request.FILES:
            return HttpResponseBadRequest()
        DirectorySync.objects.update_or_create(pk=1, defaults={'pending': True, 'failed': False})
        target = request.POST.get('next', '')
        if target.startswith('/admin/prices/'):
            return redirect(target)
        return redirect('admin:prices_collectionpoint_changelist')

    def get_urls(self):
        return [
            path('sync/', self.admin_site.admin_view(self.sync_view), name='prices_sync_shops'),
            path(
                '<int:object_id>/collect/',
                self.admin_site.admin_view(self.collect_view),
                name='prices_collectionpoint_collect',
            ),
        ] + super().get_urls()

    def collect_view(self, request, object_id):
        if request.method != 'POST':
            return HttpResponseNotAllowed(['POST'])
        point = get_object_or_404(CollectionPoint, pk=object_id)
        if not self.has_change_permission(request, point) or not request.user.has_perm(
            'prices.add_collectionrun'
        ):
            raise PermissionDenied
        try:
            run = enqueue(point, user=request.user)
            text = 'Сбор добавлен в очередь.' if run else 'Сбор уже запланирован.'
            self.message_user(request, text, messages.SUCCESS if run else messages.WARNING)
        except ValueError as error:
            self.message_user(request, str(error), messages.ERROR)
        destination = request.POST.get('next', '')
        if destination.startswith(
            '/admin/prices/collectionschedule/'
        ) and not destination.startswith('//'):
            return redirect(destination)
        return redirect(reverse('admin:prices_collectionrun_changelist'))

    def change_view(self, request, object_id, form_url='', extra_context=None):
        extra_context = dict(extra_context or {})
        point = self.get_object(request, object_id)
        extra_context.update(collection_controls(request, point))
        return super().change_view(request, object_id, form_url, extra_context)


@admin.register(CollectionSchedule)
class CollectionScheduleAdmin(admin.ModelAdmin):
    form = ScheduleForm
    change_form_template = 'admin/prices/schedule.html'
    list_display = ['point', 'enabled', 'repeat', 'next_run_at', 'ends_at']
    list_filter = ['enabled', 'kind']
    readonly_fields = ['next_run_at']

    @admin.display(description='Повтор')
    def repeat(self, obj):
        if obj.kind == CollectionSchedule.Kind.DAILY:
            return f'Ежедневно в {obj.daily_time:%H:%M}'
        minutes = obj.interval_minutes
        return f'Раз в {minutes // 60} ч' if minutes % 60 == 0 else f'Раз в {minutes} мин'

    def get_form(self, request, obj=None, **kwargs):
        # Пока справочник пуст, можно настроить расписание для уже подключённой точки.
        if request.user.has_perm('prices.add_collectionpoint'):
            shops = Shop.directory()
            if obj is not None:
                page_id = obj.point.category_url.rstrip('/').rsplit('/', 1)[-1]
                if obj.point.transport != 'browser_api' or not page_id.isdecimal():
                    return super().get_form(request, obj, **kwargs)
                shops = shops.filter(pk=page_id)
            if shops.exists():
                kwargs['form'] = StoreScheduleForm
        return super().get_form(request, obj, **kwargs)

    def changeform_view(self, request, object_id=None, form_url='', extra_context=None):
        extra_context = dict(extra_context or {})
        schedule = self.get_object(request, object_id) if object_id else None
        point = schedule.point if schedule else None
        runs = list(point.runs.all()[:5]) if point else []
        for run in runs:
            run.duration = (
                round((run.finished_at - run.started_at).total_seconds(), 1)
                if run.finished_at and run.started_at
                else None
            )
        extra_context.update(
            {
                'schedule': schedule,
                'collection_point': point,
                'runs': runs,
                'last_run': runs[0] if runs else None,
                **collection_controls(request, point),
            }
        )
        return super().changeform_view(request, object_id, form_url, extra_context)

    def save_model(self, request, obj, form, change):
        if set(form.changed_data) & {
            'enabled',
            'kind',
            'interval',
            'interval_unit',
            'daily_time',
            'point',
            'store',
            'ends_at',
        }:
            obj.next_run_at = None
        super().save_model(request, obj, form, change)


class ReadOnlyAdmin(admin.ModelAdmin):
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(CollectionRun)
class CollectionRunAdmin(ReadOnlyAdmin):
    list_display = [
        'id',
        'point',
        'trigger',
        'status',
        'requested_at',
        'started_at',
        'finished_at',
        'product_count',
    ]
    list_filter = ['status', 'trigger', 'point']
    fields = (*list_display[1:], 'requested_by')


@admin.register(Product)
class ProductAdmin(ReadOnlyAdmin):
    fields = ['name', 'category', 'description', 'url']
    list_display = ['source_id', 'name', 'category']
    search_fields = ['name', 'source_id']


@admin.register(PriceObservation)
class PriceObservationAdmin(ReadOnlyAdmin):
    list_display = ['product', 'point', 'observed_at', 'price', 'unit', 'package', 'conditional']
    fields = (*list_display, 'old_price', 'promotion', 'available', 'quality_note')
    list_filter = ['point', 'unit', 'conditional']
    search_fields = ['product__name']
