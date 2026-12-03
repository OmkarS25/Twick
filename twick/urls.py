"""
URL configuration for twick project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/5.2/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""
from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path, re_path
from django.views.static import serve

urlpatterns = [
    path("admin/", admin.site.urls),
    path("", include("tweet.urls")),
    path("accounts/", include("django.contrib.auth.urls")),
]

# In development Django serves local media. With RustFS/S3 enabled media URLs
# point at the storage endpoint instead, so this route is intentionally unused.
if settings.DEBUG and not getattr(settings, "USE_S3_STORAGE", False):
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
elif getattr(settings, "VERCEL", False) and not getattr(settings, "USE_S3_STORAGE", False):
    # Self-contained Vercel demo without an external bucket: media lives in
    # /tmp for the lifetime of the function instance. For real deployments use
    # S3/RustFS instead so uploads survive cold starts and scale across instances.
    urlpatterns += [
        re_path(
            r"^media/(?P<path>.*)$",
            serve,
            {"document_root": settings.MEDIA_ROOT},
        )
    ]
