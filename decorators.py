from functools import wraps

from django.contrib.auth.decorators import login_not_required
from django.contrib.auth.views import redirect_to_login
from django.shortcuts import render
from django.urls import reverse

from .permissions import has_site_access


def photos_login_required(view=None, *, require_access=True):
    """Log in on the photo site's own login page, then require the use_photos permission.

    The view is exempted from LoginRequiredMiddleware, whose redirect would go to the
    project-wide LOGIN_URL rather than this host's login page.
    """

    def decorator(view_func):
        @login_not_required
        @wraps(view_func)
        def wrapper(request, *args, **kwargs):
            if not request.user.is_authenticated:
                return redirect_to_login(request.get_full_path(), reverse("login"))
            if require_access and not has_site_access(request.user):
                return render(request, "photos/no_access.html", status=403)
            return view_func(request, *args, **kwargs)

        return wrapper

    return decorator(view) if view is not None else decorator
