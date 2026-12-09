from django.urls import path

from . import views

urlpatterns = [
    path("tizen/<slug:key>/", views.tizen_config, name="tizen_config"),
    path("tizen/<slug:key>/sssp_config.xml", views.tizen_config, name="tizen_config_xml"),
    path("tizen/<slug:key>/sssp_dl.wgt", views.tizen_wgt, name="tizen_wgt"),
    path("tizen/<slug:key>/eenvoudig/", views.tizen_eenvoudig_config, name="tizen_eenvoudig"),
    path("tizen/<slug:key>/eenvoudig/sssp_config.xml", views.tizen_eenvoudig_config),
    path("tizen/<slug:key>/eenvoudig/sssp_dl.wgt", views.tizen_eenvoudig_wgt),
    path("api/app/<slug:key>/", views.api_app, name="api_app"),
    path("player/<slug:key>/", views.player, name="player"),
    path("voorbeeld/<int:pk>/", views.preview, name="preview"),
    path("api/player/<slug:key>/", views.api_playlist, name="api_playlist"),
    path("api/voorbeeld/<int:pk>/", views.api_preview, name="api_preview"),
    path("voorbeeld/sjabloon/<int:pk>/", views.sjabloon_preview, name="sjabloon_preview"),
    path("api/sjabloon/<int:pk>/", views.api_sjabloon, name="api_sjabloon"),
    path("api/dagoverzicht/", views.api_dayoverview, name="api_dayoverview"),
    path("beheer-hulp/yesplan-velden/", views.yesplan_explore, name="yesplan_explore"),
    path("voorbeeld/slideshow/<int:pk>/", views.slideshow_preview, name="slideshow_preview"),
    path("api/slideshow/<int:pk>/", views.api_slideshow, name="api_slideshow"),
    path("gezond/", views.health, name="health"),
    # Kort adres om met de afstandsbediening in te typen: http://server/artiesteningang
    # Moet als laatste staan, zodat beheer/, api/ enz. altijd voorgaan.
    path("<slug:key>/", views.player, name="player_kort"),
]
