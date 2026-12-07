"""URLconf for the photo site's hostname.

Map the host to this module in the project's VirtualHostMiddleware, e.g.
    "photos.fentarr.family": "photos.urls",
"""
from django.contrib.auth.decorators import login_not_required
from django.urls import path
from django.views.generic import RedirectView

from . import api, auth_views, views
from photos.admin import  photoAdminSite
from django.contrib import admin

urlpatterns = [
    path("", login_not_required(RedirectView.as_view(pattern_name="album_list", permanent=False))),
    # Accounts (this site's own pages; created by an admin, no public signup)
    path("accounts/login/", auth_views.LoginView.as_view(), name="login"),
    path("accounts/logout/", auth_views.LogoutView.as_view(), name="logout"),
    path("accounts/password_change/", auth_views.PasswordChangeView.as_view(), name="password_change"),
    path("accounts/password_change/done/", auth_views.PasswordChangeDoneView.as_view(), name="password_change_done"),
    path("accounts/password_reset/", auth_views.PasswordResetView.as_view(), name="password_reset"),
    path("accounts/password_reset/done/", auth_views.PasswordResetDoneView.as_view(), name="password_reset_done"),
    path("accounts/reset/<uidb64>/<token>/", auth_views.PasswordResetConfirmView.as_view(),
         name="password_reset_confirm"),
    path("accounts/reset/done/", auth_views.PasswordResetCompleteView.as_view(), name="password_reset_complete"),
    # Pages
    path("albums/", views.album_list, name="album_list"),
    path("albums/new/", views.album_create, name="album_create"),
    path("albums/<uuid:album_id>/", views.album_detail, name="album_detail"),
    path("albums/<uuid:album_id>/members/", views.album_members, name="album_members"),
    path("photos/", views.all_photos, name="all_photos"),
    path("upload/", views.upload, name="upload"),
    # JSON API
    path("api/albums/<uuid:album_id>/", api.album_detail, name="api_album"),
    path("api/albums/<uuid:album_id>/uploads/sign/", api.sign_upload, name="api_sign_upload"),
    path("api/photos/<uuid:photo_id>/", api.photo_detail, name="api_photo"),
    path("api/photos/<uuid:photo_id>/finalize/", api.finalize_upload, name="api_finalize"),
    path("api/photos/<uuid:photo_id>/tags/", api.photo_tags, name="api_photo_tags"),
    path("api/photos/<uuid:photo_id>/move/", api.move_photo, name="api_move_photo"),
    path("api/photos/<uuid:photo_id>/favorite/", api.photo_favorite, name="api_photo_favorite"),
    path("api/photos/bulk-tag/", api.bulk_tag, name="api_bulk_tag"),
    path("api/photos/bulk-delete/", api.bulk_delete, name="api_bulk_delete"),
    path("api/tags/", api.tag_suggestions, name="api_tags"),
    path("admin/", photoAdminSite.urls),
    path("su/", admin.site.urls)
]
