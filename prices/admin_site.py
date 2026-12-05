from django.contrib.admin import AdminSite
from django.contrib.admin.apps import AdminConfig
from django.shortcuts import redirect
from django.urls import reverse


class PriceWatchAdminSite(AdminSite):
    site_header = 'PriceWatch'
    site_title = 'PriceWatch'
    index_template = 'management/index.html'
    app_index_template = 'management/index.html'
    password_change_template = 'management/password.html'
    password_change_done_template = 'management/password_done.html'
    logout_template = 'management/logout.html'

    def register(self, model_or_iterable, admin_class=None, **options):
        from django.contrib.admin import ModelAdmin

        from .management_admin import ManagementAdminMixin

        admin_class = admin_class or ModelAdmin
        custom = type(f'Managed{admin_class.__name__}', (ManagementAdminMixin, admin_class), {})

        if getattr(admin_class, 'change_form_template', None) == 'admin/prices/schedule.html':
            custom.add_form_template = custom.change_form_template = (
                admin_class.change_form_template
            )
        return super().register(model_or_iterable, custom, **options)

    def each_context(self, request):
        context = super().each_context(request)
        if request.path.startswith(
            (
                '/admin/prices/collectionpoint/',
                '/admin/prices/collectionschedule/',
                '/admin/prices/city/',
            )
        ):
            from django.db.models import Count, Max

            from .models import DirectorySync, Shop

            context['directory'] = Shop.directory().aggregate(
                shops=Count('pk'), cities=Count('city', distinct=True), updated=Max('synced_at')
            )
            context['sync'] = DirectorySync.objects.filter(pk=1).first()
        labels = {
            'prices.product': 'Товары',
            'prices.collectionpoint': 'Точки сбора',
            'prices.collectionschedule': 'Расписания',
            'prices.collectionrun': 'Журнал запусков',
            'prices.priceobservation': 'История цен',
            'prices.city': 'Города',
            'auth.user': 'Пользователи',
            'auth.group': 'Роли',
        }
        nav = []
        for label, title in labels.items():
            entry = next(
                (
                    (model, model_admin)
                    for model, model_admin in self._registry.items()
                    if model._meta.label_lower == label
                ),
                None,
            )
            if entry and entry[1].has_view_or_change_permission(request):
                opts = entry[0]._meta
                url = reverse(f'admin:{opts.app_label}_{opts.model_name}_changelist')
                nav.append({'title': title, 'url': url, 'active': request.path.startswith(url)})
        context['management_nav'] = nav
        return context

    def index(self, request, extra_context=None):
        if request.user.has_perm('prices.view_collectionschedule'):
            from .models import CollectionSchedule

            schedule = CollectionSchedule.objects.order_by('pk').first()
            if schedule:
                return redirect(
                    reverse('admin:prices_collectionschedule_change', args=[schedule.pk])
                )
        return super().index(request, extra_context)


class PriceWatchAdminConfig(AdminConfig):
    default_site = 'prices.admin_site.PriceWatchAdminSite'
