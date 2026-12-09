from django.urls import path

from . import views

urlpatterns = [
    path("player/<slug:key>/", views.player, name="player"),
    path("voorbeeld/<int:pk>/", views.preview, name="preview"),
    path("api/player/<slug:key>/", views.api_playlist, name="api_playlist"),
    path("api/voorbeeld/<int:pk>/", views.api_preview, name="api_preview"),
    path("voorbeeld/sjabloon/<int:pk>/", views.sjabloon_preview, name="sjabloon_preview"),
    path("api/sjabloon/<int:pk>/", views.api_sjabloon, name="api_sjabloon"),
    path("api/dagoverzicht/", views.api_dayoverview, name="api_dayoverview"),
    path("beheer-hulp/yesplan-velden/", views.yesplan_explore, name="yesplan_explore"),
    path("gezond/", views.health, name="health"),
    # Kort adres om met de afstandsbediening in te typen: http://server/artiesteningang
    # Moet als laatste staan, zodat beheer/, api/ enz. altijd voorgaan.
    path("<slug:key>/", views.player, name="player_kort"),
]
