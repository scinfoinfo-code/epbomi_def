from django.contrib import admin
from django.urls import path, include, re_path
from AppInvite.securite import media_protege
from django.templatetags.static import static as static_url
from django.views.generic import RedirectView


urlpatterns = [
    path('favicon.ico', RedirectView.as_view(url=static_url('AppInvite/images/IC.ico'), permanent=False)),
    path('admin/', admin.site.urls),
    path('', include('AppInvite.urls')),
    path('select2/', include('django_select2.urls')),  #l'application de django_select2 permet de rechercher dans des listes déroulantes
]

# Fichiers envoyés (media/) : service PROTÉGÉ par Django, en développement comme en production.
# La racine (logo) reste publique ; tout sous-dossier (pièces comptables, CNI, photos...) exige une session.
urlpatterns += [re_path(r'^media/(?P<path>.*)$', media_protege)]
