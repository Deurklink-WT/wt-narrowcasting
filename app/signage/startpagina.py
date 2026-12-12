"""Startpagina van het beheer: in één oogopslag zien of alles draait.

Bovenaan snelknoppen voor wat je het vaakst doet, daaronder meldingen (scherm zonder verbinding,
Yesplan-fout, inhoud die nergens staat), per scherm wat er nu op staat, en wat er laatst is gewijzigd.
"""
from django.urls import reverse
from django.utils import timezone

from . import spelerlog
from .models import ContentItem, Screen, YesplanSettings


def _tijd(dt):
    if not dt:
        return ""
    lokaal = timezone.localtime(dt)
    if lokaal.date() == timezone.localdate():
        return "vandaag " + lokaal.strftime("%H:%M")
    return lokaal.strftime("%d-%m %H:%M")


def _zichtbare_schermen(user):
    from .admin import allowed_groups, can_manage_all

    qs = Screen.objects.filter(is_active=True).select_related("group").order_by("name")
    if user.has_perm("signage.view_screen") or can_manage_all(user):
        return list(qs)
    return list(qs.filter(group__in=allowed_groups(user)))


def _lopende_items(nu):
    """Alle planning die nu speelt, met de schermen en groepen erbij: één keer ophalen voor alle schermen."""
    items = (ContentItem.objects.filter(is_active=True).select_related("slideshow")
             .prefetch_related("groups", "screens").order_by("order", "title"))
    lopend = [i for i in items if i.plays_at(nu)]
    for i in lopend:  # één keer uitrekenen in plaats van per scherm opnieuw
        i.wt_schermen = {s.pk for s in i.screens.all()}
        i.wt_groepen = {g.pk for g in i.groups.all()}
    return lopend


def _nu_op(screen, lopend):
    """Titels van wat er nu op het scherm staat (zelfde regels als items_for_screen en de player)."""
    titels = []
    for item in lopend:
        if item.orientation not in ("all", screen.orientation):
            continue
        if not (screen.pk in item.wt_schermen or (screen.group_id and screen.group_id in item.wt_groepen)):
            continue
        titels.append(item.slideshow.name if item.kind == ContentItem.KIND_SLIDESHOW and item.slideshow_id
                      else item.title)
    return titels


def snelknoppen(user):
    knoppen = []
    if user.has_perm("signage.add_contentitem"):
        knoppen.append(("➕", "Nieuwe planning", "Iets op een scherm zetten", reverse("admin:signage_contentitem_add"), ""))
    if user.has_perm("signage.add_mediafile"):
        knoppen.append(("⬆️", "Bestanden uploaden", "Foto's en video's naar Media",
                        reverse("admin:signage_mediafile_upload"), ""))
    if user.has_perm("signage.view_contentitem"):
        knoppen.append(("📅", "Agenda", "Voorstellingen en planning per week", reverse("agenda"), "licht"))
    if user.has_perm("signage.view_screen"):
        knoppen.append(("🖥️", "Schermen", "Aan/uit, testbeeld, verversen", reverse("admin:signage_screen_changelist"),
                        "licht"))
    return [{"ico": i, "titel": t, "uitleg": u, "url": url, "klasse": k} for i, t, u, url, k in knoppen]


def meldingen(user, schermen):
    from .admin import allowed_groups, can_manage_all

    uit = []
    nu = timezone.now()
    weg = [s for s in schermen if s.last_seen and not s.is_online]
    if weg:
        namen = ", ".join(f"{s.name} (sinds {_tijd(s.last_seen)})" for s in weg[:6])
        meer = f" en nog {len(weg) - 6}" if len(weg) > 6 else ""
        uit.append({"soort": "fout", "tekst": f"Geen verbinding met {namen}{meer}.",
                    "link": reverse("admin:signage_screen_changelist") if user.has_perm("signage.view_screen") else "",
                    "linktekst": "Naar Schermen"})
    nooit = [s for s in schermen if not s.last_seen]
    if nooit:
        uit.append({"soort": "", "tekst": "Nog nooit verbonden: " + ", ".join(s.name for s in nooit[:6])
                    + (f" en nog {len(nooit) - 6}" if len(nooit) > 6 else "")
                    + ". Open het webadres van het scherm in de URL Launcher.", "link": "", "linktekst": ""})

    # Wat de schermen zelf meldden (video bleef hangen, bestand laadde niet): alleen bij online schermen,
    # want van offline schermen zie je hierboven al een melding.
    haperend = spelerlog.fouten_recent([s.pk for s in schermen if s.is_online])
    if haperend:
        namen = [s for s in schermen if s.pk in haperend]
        delen = ", ".join(f"{s.name} ({haperend[s.pk]}×)" for s in namen[:6])
        meer = f" en nog {len(namen) - 6}" if len(namen) > 6 else ""
        eerste = namen[0]
        uit.append({"soort": "", "tekst": f"Gehaperd in de afgelopen 24 uur: {delen}{meer}. "
                    "Bijvoorbeeld een video die bleef hangen of een bestand dat niet laadde.",
                    "link": reverse("admin:signage_screen_change", args=[eerste.pk])
                    if user.has_perm("signage.view_screen") else "",
                    "linktekst": "Wat er gemeld is" if len(namen) == 1 else f"Bekijk {eerste.name}"})

    if user.has_perm("signage.view_yesplansettings"):
        cfg = YesplanSettings.load()
        if cfg.last_error:
            uit.append({"soort": "fout", "tekst": f"Yesplan: {cfg.last_error}",
                        "link": reverse("admin:signage_yesplansettings_changelist"), "linktekst": "Yesplan-instellingen"})

    if user.has_perm("signage.view_contentitem"):
        items = ContentItem.objects.filter(is_active=True)
        if not can_manage_all(user):
            items = items.filter(groups__in=allowed_groups(user)).distinct()
        lijst = reverse("admin:signage_contentitem_changelist")
        nergens = items.filter(groups=None, screens=None).count()
        if nergens:
            tekst = "1 planning staat" if nergens == 1 else f"{nergens} planningen staan"
            uit.append({"soort": "", "tekst": f"{tekst} aan, maar op geen enkel scherm of schermgroep.",
                        "link": f"{lijst}?status=nergens", "linktekst": "Bekijken"})
        verlopen = items.filter(end__lt=nu).count()
        if verlopen:
            tekst = "1 planning is" if verlopen == 1 else f"{verlopen} planningen zijn"
            uit.append({"soort": "", "tekst": f"{tekst} verlopen en staat dus niet meer op een scherm. "
                        "Je kunt ze uitzetten of verwijderen.",
                        "link": f"{lijst}?status=verlopen", "linktekst": "Opruimen"})
    return uit


def scherm_kaarten(schermen):
    nu = timezone.now()
    lopend = _lopende_items(nu) if schermen else []
    haperingen = spelerlog.fouten_recent([s.pk for s in schermen])
    kaarten = []
    for s in schermen:
        if s.is_online:
            status, klasse = "verbonden", "online"
        elif s.last_seen:
            status, klasse = "geen verbinding", "offline"
        else:
            status, klasse = "nog nooit verbonden", "nooit"
        kaarten.append({
            "scherm": s,
            "status": status,
            "klasse": klasse,
            "gezien": _tijd(s.last_seen),
            "nu": _nu_op(s, lopend),
            "haperingen": haperingen.get(s.pk, 0),
            "url": reverse("admin:signage_screen_change", args=[s.pk]),
            "player": reverse("player_kort", args=[s.key]),
        })
    return kaarten


def laatst_gewijzigd(user, n=6):
    from .admin import allowed_groups, can_manage_all

    if not user.has_perm("signage.view_contentitem"):
        return []
    items = ContentItem.objects.select_related("created_by")
    if not can_manage_all(user):
        items = items.filter(groups__in=allowed_groups(user)).distinct()
    return [{"item": i, "wanneer": _tijd(i.modified),
             "url": reverse("admin:signage_contentitem_change", args=[i.pk])}
            for i in items.order_by("-modified")[:n]]


def context(request):
    user = request.user
    schermen = _zichtbare_schermen(user)
    berichten = meldingen(user, schermen)
    return {
        "wt_start": True,
        "wt_snel": snelknoppen(user),
        "wt_meldingen": berichten,
        "wt_alles_goed": bool(schermen) and not any(m["soort"] == "fout" for m in berichten),
        "wt_schermen": scherm_kaarten(schermen),
        "wt_gewijzigd": laatst_gewijzigd(user),
        "wt_mag_schermen_zien": user.has_perm("signage.view_screen"),
    }
