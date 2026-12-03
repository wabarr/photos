from django import template

from photos.conf import photo_settings

register = template.Library()


@register.simple_tag
def photos_site_name():
    return photo_settings.SITE_NAME
