from django.contrib import admin
from django.conf import settings
from django.conf.urls.static import static
from django.contrib.staticfiles.storage import staticfiles_storage
from django.http import Http404, HttpResponseRedirect
from django.urls import include, path
from django.utils.encoding import filepath_to_uri
from django.views.decorators.http import require_safe
from django.views.static import serve

from store import cms_views
from store.uploads import stored_image_url


def favicon(request):
    return HttpResponseRedirect(staticfiles_storage.url("store/images/favicon.svg"))


@require_safe
def legacy_cloud_media(request, name):
    if name.split("/", 1)[0].casefold() == "requests":
        raise Http404
    key = f"media/{name}"
    url = stored_image_url(key)
    if not url:
        raise Http404
    if url != f"/media/{filepath_to_uri(key)}":
        return HttpResponseRedirect(url)
    if settings.DEBUG:
        return serve(request, key, document_root=settings.MEDIA_ROOT)
    raise Http404


urlpatterns = [
    path("favicon.ico", favicon, name="favicon"),
    path("admin/login/", cms_views.AdminLoginView.as_view(), name="admin_login"),
    path("admin/", admin.site.urls),
    path("", include("store.urls")),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)

if settings.MEDIA_URL.startswith(("https://", "http://")):
    def redirect_legacy_media(request, name):
        if "\\" in name or any(part in {".", ".."} for part in name.split("/")):
            raise Http404
        return HttpResponseRedirect(f"{settings.MEDIA_URL.rstrip('/')}/{filepath_to_uri(name)}")

    # Older page blocks can contain a literal /media/ URL.
    urlpatterns.insert(0, path("media/<path:name>", redirect_legacy_media))

# Old HTML and bookmarks can point at the local URL of a Cloudinary key.
urlpatterns.insert(0, path("media/media/<path:name>", legacy_cloud_media))
