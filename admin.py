from django.contrib import admin

from .models import Album, AlbumMembership, Photo, Tag


class MembershipInline(admin.TabularInline):
    model = AlbumMembership
    fk_name = "album"
    extra = 0
    raw_id_fields = ["user", "added_by"]


@admin.register(Album)
class AlbumAdmin(admin.ModelAdmin):
    list_display = ["name", "owner", "created_at"]
    search_fields = ["name", "owner__username"]
    raw_id_fields = ["owner", "cover_photo"]
    inlines = [MembershipInline]


@admin.register(Photo)
class PhotoAdmin(admin.ModelAdmin):
    list_display = ["__str__", "album", "uploaded_by", "status", "sort_date"]
    list_filter = ["status"]
    search_fields = ["title", "original_filename", "album__name"]
    raw_id_fields = ["album", "uploaded_by"]
    filter_horizontal = ["tags"]


@admin.register(Tag)
class TagAdmin(admin.ModelAdmin):
    list_display = ["name", "slug"]
    search_fields = ["name"]
