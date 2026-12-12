from django.conf import settings
from django.contrib import admin
from django.urls import include, path
from django.views.generic import RedirectView

from signage import agenda, versie

admin.site.site_header = "Narrowcasting Wilminktheater"
admin.site.site_title = "Narrowcasting WT"
admin.site.index_title = "Beheer"

urlpatterns = [
    path("", RedirectView.as_view(url="/beheer/", permanent=False)),
    path("beheer/agenda/", agenda.agenda, name="agenda"),
    path("beheer/agenda/data/", agenda.agenda_data, name="agenda_data"),
    path("beheer/agenda/verplaats/", agenda.agenda_move, name="agenda_move"),
    path("beheer/agenda/zalen/", agenda.agenda_zalen_opslaan, name="agenda_zalen_opslaan"),
    path("beheer/versie/", admin.site.admin_view(versie.pagina), name="versie"),
    path("beheer/bewegwijzering/", agenda.bewegwijzering, name="bewegwijzering"),
    path("beheer/bewegwijzering/data/", agenda.bewegwijzering_data, name="bewegwijzering_data"),
    path("beheer/bewegwijzering/actie/", agenda.bewegwijzering_actie, name="bewegwijzering_actie"),
    path("beheer/", admin.site.urls),
    path("", include("signage.urls")),
]

if settings.DEBUG:
    from django.conf.urls.static import static

    from signage import rangeserve

    # Lokaal zonder nginx: met byte ranges, anders spelen video's niet af op Samsung-schermen
    urlpatterns += static(settings.MEDIA_URL, view=rangeserve.serve, document_root=settings.MEDIA_ROOT)
