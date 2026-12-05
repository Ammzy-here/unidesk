from django import template

from portal.utils import STATUS_DISPLAY_META

register = template.Library()


@register.filter
def status_badge_class(status_value: str) -> str:
    meta = STATUS_DISPLAY_META.get(status_value, {'badge': 'secondary'})
    return f'badge-status-{meta["badge"]}'


@register.filter
def status_icon(status_value: str) -> str:
    meta = STATUS_DISPLAY_META.get(status_value, {'icon': 'circle'})
    return meta['icon']
