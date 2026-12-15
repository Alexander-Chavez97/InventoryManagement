from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.urls import include, path
from rest_framework.routers import DefaultRouter
from inventory.api import EbayCancelView, EbayOrderView, ItemViewSet
from main.views import healthz

router = DefaultRouter()
router.register(r"items", ItemViewSet, basename="item")

urlpatterns = [
    path("healthz/", healthz, name="healthz"),
    path("admin/", admin.site.urls),
    path("login/", auth_views.LoginView.as_view(template_name="registration/login.html"), name="login"),
    path("logout/", auth_views.LogoutView.as_view(), name="logout"),
    path("", include("inventory.urls")),
    path("api/ebay-orders/", EbayOrderView.as_view(), name="api_ebay_orders"),
    path("api/ebay-orders/cancel/", EbayCancelView.as_view(), name="api_ebay_cancel"),
    path("api/", include(router.urls)),
    path("accounts/password_change/", auth_views.PasswordChangeView.as_view(
        template_name="registration/password_change_form.html"
    ), name="password_change"),
    path("accounts/password_change/done/", auth_views.PasswordChangeDoneView.as_view(
        template_name="registration/password_change_done.html"
    ), name="password_change_done"),

]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
