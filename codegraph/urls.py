from django.contrib import admin
from django.urls import path, include
from django.conf import settings
from django.conf.urls.static import static

from analyzer import views as analyzer_views
from codegraph import views as codegraph_views

handler400 = 'codegraph.views.handler400'
handler403 = 'codegraph.views.handler403'
handler404 = 'codegraph.views.handler404'
handler500 = 'codegraph.views.handler500'

urlpatterns = [
    path('admin/', admin.site.urls),
    path('', analyzer_views.landing, name='landing'),
    path('health/', codegraph_views.health, name='health'),
    path('healthz/', codegraph_views.health, name='healthz'),
    path('robots.txt', codegraph_views.robots_txt, name='robots_txt'),
    path('sitemap.xml', codegraph_views.sitemap_xml, name='sitemap_xml'),
    path('analyzer/', include('analyzer.urls')),
    path('', include('accounts.urls')),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
