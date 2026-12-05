from datetime import datetime

from django import forms
from django.contrib.admin.utils import display_for_field, label_for_field, lookup_field, quote
from django.contrib.admin.widgets import RelatedFieldWidgetWrapper
from django.urls import reverse
from django.utils import timezone
from django.utils.text import capfirst
from django.utils.translation import gettext


def present(value, field=None):
    if value is None or value == '':
        return '-'
    if isinstance(value, bool):
        return 'Да' if value else 'Нет'
    if field:
        return display_for_field(value, field, '-')
    return str(value)


class ManagementAdminMixin:
    change_list_template = 'management/list.html'
    change_form_template = 'management/form.html'
    add_form_template = 'management/form.html'
    delete_confirmation_template = 'management/delete.html'
    object_history_template = 'management/history.html'
    change_user_password_template = 'management/password.html'
    list_per_page = 25
    actions = None

    def get_form(self, request, obj=None, **kwargs):
        form = super().get_form(request, obj, **kwargs)
        for field in form.base_fields.values():
            widget = field.widget
            if isinstance(widget, RelatedFieldWidgetWrapper):
                widget = widget.widget
            if isinstance(widget, forms.SelectMultiple):
                widget = forms.CheckboxSelectMultiple(
                    attrs={'class': 'permission-choices'}, choices=widget.choices
                )
                field.help_text = (
                    str(field.help_text)
                    .replace(
                        gettext(
                            'Hold down “Control”, or “Command” on a Mac, to select more than one.'
                        ),
                        '',
                    )
                    .strip()
                )
            elif isinstance(field, forms.DateTimeField):
                widget = forms.DateTimeInput(
                    format='%Y-%m-%dT%H:%M:%S', attrs={'type': 'datetime-local', 'step': 1}
                )
            elif isinstance(field, forms.DateField):
                widget = forms.DateInput(format='%Y-%m-%d', attrs={'type': 'date'})
            elif isinstance(field, forms.TimeField):
                widget = forms.TimeInput(format='%H:%M', attrs={'type': 'time'})
            field.widget = widget
        return form

    def changelist_view(self, request, extra_context=None):
        response = super().changelist_view(request, extra_context)
        context = getattr(response, 'context_data', None)
        if not context or 'cl' not in context:
            return response
        cl = context['cl']
        columns = [name for name in cl.list_display if name != 'action_checkbox']
        headers = [capfirst(label_for_field(name, self.model, self)) for name in columns]
        rows = []
        for obj in cl.result_list:
            cells = []
            for name, label in zip(columns, headers):
                field, _, value = lookup_field(name, obj, self)
                cells.append(
                    {
                        'label': label,
                        'value': timezone.localtime(value).strftime('%d.%m.%Y %H:%M')
                        if isinstance(value, datetime)
                        else present(value, field),
                        'status': name in ('status', 'enabled', 'is_active', 'context_confirmed'),
                        'tone': 'increase'
                        if value in ('failed', 'partial')
                        else 'neutral'
                        if value is False
                        else '',
                    }
                )
            rows.append({'cells': cells, 'url': cl.url_for_result(obj)})
        filters = [
            {'title': spec.title, 'choices': list(spec.choices(cl))} for spec in cl.filter_specs
        ]
        pages = [
            {'label': n, 'url': cl.get_query_string({'p': n}), 'active': n == cl.page_num}
            if n != cl.paginator.ELLIPSIS
            else {'label': n}
            for n in cl.paginator.get_elided_page_range(cl.page_num, on_each_side=1, on_ends=1)
        ]
        context.update(
            management_headers=headers,
            management_rows=rows,
            management_filters=filters,
            management_pages=pages,
            search_params=[
                (key, value)
                for key, values in request.GET.lists()
                if key not in ('q', 'p', 'e')
                for value in values
            ],
        )
        return response

    def render_change_form(self, request, context, add=False, change=False, form_url='', obj=None):
        adminform = context.get('adminform')
        groups = []
        if adminform:
            for fieldset in adminform:
                fields = []
                for line in fieldset:
                    for item in line:
                        if item.is_readonly:
                            name = item.field['name']
                            if name == 'password':
                                continue
                            field, _, value = lookup_field(
                                name, obj or adminform.form.instance, self
                            )
                            fields.append(
                                {
                                    'label': capfirst(item.field['label']),
                                    'value': present(value, field),
                                    'readonly': True,
                                    'name': name,
                                }
                            )
                        elif item.field.name != 'password':
                            fields.append(
                                {
                                    'bound': item.field,
                                    'name': item.field.name,
                                    'checkbox': item.is_checkbox,
                                }
                            )
                if fields:
                    groups.append({'name': fieldset.name, 'fields': fields})
        opts = self.model._meta
        context.update(
            management_groups=groups,
            management_list_url=reverse(f'admin:{opts.app_label}_{opts.model_name}_changelist'),
            management_delete_url=reverse(
                f'admin:{opts.app_label}_{opts.model_name}_delete', args=[quote(obj.pk)]
            )
            if obj
            else '',
            management_history_url=reverse(
                f'admin:{opts.app_label}_{opts.model_name}_history', args=[quote(obj.pk)]
            )
            if obj
            else '',
        )
        if opts.label_lower == 'auth.user' and obj and self.has_change_permission(request, obj):
            context['management_password_url'] = reverse(
                'admin:auth_user_password_change', args=[quote(obj.pk)]
            )
        return super().render_change_form(request, context, add, change, form_url, obj)
