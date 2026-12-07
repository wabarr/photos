from django.contrib import admin


class PhotoSiteAdmin(admin.AdminSite):
    site_header = "Fentarr Photos Admin"

photoAdminSite = PhotoSiteAdmin(name='Fentarr Photos Admin')

from .models import Album, AlbumMembership, Favorite, Photo, Tag


class MembershipInline(admin.TabularInline):
    model = AlbumMembership
    fk_name = "album"
    extra = 0
    raw_id_fields = ["user", "added_by"]



class AlbumAdmin(admin.ModelAdmin):
    list_display = ["name", "owner", "created_at"]
    search_fields = ["name", "owner__username"]
    raw_id_fields = ["owner", "cover_photo"]
    inlines = [MembershipInline]



class PhotoAdmin(admin.ModelAdmin):
    list_display = ["__str__", "album", "uploaded_by", "status", "sort_date"]
    list_filter = ["status"]
    search_fields = ["title", "original_filename", "album__name"]
    raw_id_fields = ["album", "uploaded_by"]
    filter_horizontal = ["tags"]


class TagAdmin(admin.ModelAdmin):
    list_display = ["name", "slug"]
    search_fields = ["name"]


photoAdminSite.register(Album, AlbumAdmin)
photoAdminSite.register(Photo, PhotoAdmin)
photoAdminSite.register(Tag, TagAdmin)


class FavoriteAdmin(admin.ModelAdmin):
    list_display = ["user", "photo", "created_at"]
    search_fields = ["user__username", "photo__title", "photo__original_filename"]
    raw_id_fields = ["user", "photo"]


photoAdminSite.register(Favorite, FavoriteAdmin)