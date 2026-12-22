"""What a push says and which page it opens.

Read on a locked screen by whoever holds the phone: no amounts, notes, emails or
error details. Fixed copy, unlike the email/Telegram templates.
"""

from app.i18n import localize_iso

BROADCAST_CHARS = 200

_TEXTS = {
    "it": {
        "test": ("Notifica di prova", "Le notifiche funzionano su questo dispositivo."),
        "soon": ("Scadenza vicina", "Il tuo abbonamento scade tra {days} giorni ({expiry})."),
        "tomorrow": ("Scadenza vicina", "Il tuo abbonamento scade domani."),
        "today": ("Abbonamento in scadenza", "Il tuo abbonamento scade oggi."),
        "overdue": ("Abbonamento scaduto", "Il tuo abbonamento è scaduto il {expiry}."),
        "suspended": ("Accesso sospeso", "Il tuo abbonamento è scaduto il {expiry}: rinnova "
                                         "per riattivare l'accesso."),
        "user_renewal_paid": ("Rinnovo confermato", "Il tuo abbonamento ora scade il {expiry}."),
        "user_library_given": ("Nuove librerie su Plex", "{titles}: fino al {expiry} compreso."),
        "user_library_end": ("Accesso temporaneo in scadenza",
                             "{titles}: ultimo giorno il {expiry}."),
        "manager_renewal_request": ("Richiesta di rinnovo", "{user_name} ha chiesto un rinnovo."),
        "manager_digest": ("Riepilogo incassi", "Utenti da incassare: {count}."),
        "manager_trial_removal": ("Prova scaduta", "La prova di {user_name} è scaduta: "
                                                   "è ancora sul server Plex."),
        "job_failed": ("Lavoro automatico non riuscito", "{job}: non riuscito."),
        "job_partial": ("Lavoro automatico con problemi", "{job}: completato con problemi."),
        "broadcast": ("Comunicazione", "{message}"),
    },
    "en": {
        "test": ("Test notification", "Notifications work on this device."),
        "soon": ("Expiring soon", "Your subscription expires in {days} days ({expiry})."),
        "tomorrow": ("Expiring soon", "Your subscription expires tomorrow."),
        "today": ("Subscription expiring", "Your subscription expires today."),
        "overdue": ("Subscription expired", "Your subscription expired on {expiry}."),
        "suspended": ("Access suspended", "Your subscription expired on {expiry}: renew "
                                          "to get access back."),
        "user_renewal_paid": ("Renewal confirmed", "Your subscription now expires on {expiry}."),
        "user_library_given": ("New libraries on Plex", "{titles}: until {expiry} included."),
        "user_library_end": ("Temporary access ending",
                             "{titles}: last day {expiry}."),
        "manager_renewal_request": ("Renewal request", "{user_name} asked for a renewal."),
        "manager_digest": ("Collection digest", "Users to collect from: {count}."),
        "manager_trial_removal": ("Trial expired", "{user_name}'s trial has expired: "
                                                   "still on the Plex server."),
        "job_failed": ("Background job failed", "{job}: failed."),
        "job_partial": ("Background job with problems", "{job}: finished with problems."),
        "broadcast": ("Announcement", "{message}"),
    },
    "fr": {
        "test": ("Notification de test", "Les notifications fonctionnent sur cet appareil."),
        "soon": ("Bientôt expiré", "Votre abonnement expire dans {days} jours ({expiry})."),
        "tomorrow": ("Bientôt expiré", "Votre abonnement expire demain."),
        "today": ("Abonnement à renouveler", "Votre abonnement expire aujourd'hui."),
        "overdue": ("Abonnement expiré", "Votre abonnement a expiré le {expiry}."),
        "suspended": ("Accès suspendu", "Votre abonnement a expiré le {expiry} : renouvelez-le "
                                        "pour retrouver l'accès."),
        "user_renewal_paid": ("Renouvellement confirmé",
                              "Votre abonnement expire maintenant le {expiry}."),
        "user_library_given": ("Nouvelles bibliothèques sur Plex", "{titles} : jusqu'au {expiry} inclus."),
        "user_library_end": ("Fin d'un accès temporaire",
                             "{titles} : dernier jour le {expiry}."),
        "manager_renewal_request": ("Demande de renouvellement",
                                    "{user_name} a demandé un renouvellement."),
        "manager_digest": ("Récapitulatif des encaissements",
                           "Utilisateurs à encaisser : {count}."),
        "manager_trial_removal": ("Essai expiré", "L'essai de {user_name} a expiré : "
                                                  "toujours sur le serveur Plex."),
        "job_failed": ("Échec d'une tâche automatique", "{job} : échec."),
        "job_partial": ("Problème dans une tâche automatique",
                        "{job} : terminé avec des problèmes."),
        "broadcast": ("Annonce", "{message}"),
    },
    "de": {
        "test": ("Testbenachrichtigung", "Benachrichtigungen funktionieren auf diesem Gerät."),
        "soon": ("Läuft bald ab", "Dein Abo läuft in {days} Tagen ab ({expiry})."),
        "tomorrow": ("Läuft bald ab", "Dein Abo läuft morgen ab."),
        "today": ("Abo läuft ab", "Dein Abo läuft heute ab."),
        "overdue": ("Abo abgelaufen", "Dein Abo ist am {expiry} abgelaufen."),
        "suspended": ("Zugang gesperrt", "Dein Abo ist am {expiry} abgelaufen: Verlängere es, "
                                         "um wieder Zugang zu haben."),
        "user_renewal_paid": ("Verlängerung bestätigt", "Dein Abo läuft jetzt am {expiry} ab."),
        "user_library_given": ("Neue Bibliotheken auf Plex", "{titles}: bis einschließlich {expiry}."),
        "user_library_end": ("Befristeter Zugang endet",
                             "{titles}: letzter Tag am {expiry}."),
        "manager_renewal_request": ("Verlängerungsanfrage",
                                    "{user_name} möchte das Abo verlängern."),
        "manager_digest": ("Zahlungsübersicht", "Benutzer, bei denen zu kassieren ist: {count}."),
        "manager_trial_removal": ("Test abgelaufen", "Der Test von {user_name} ist abgelaufen: "
                                                     "noch auf dem Plex-Server."),
        "job_failed": ("Automatische Aufgabe fehlgeschlagen", "{job}: fehlgeschlagen."),
        "job_partial": ("Automatische Aufgabe mit Problemen", "{job}: mit Problemen beendet."),
        "broadcast": ("Mitteilung", "{message}"),
    },
    "es": {
        "test": ("Notificación de prueba", "Las notificaciones funcionan en este dispositivo."),
        "soon": ("Vence pronto", "Tu suscripción vence en {days} días ({expiry})."),
        "tomorrow": ("Vence pronto", "Tu suscripción vence mañana."),
        "today": ("Suscripción a punto de vencer", "Tu suscripción vence hoy."),
        "overdue": ("Suscripción caducada", "Tu suscripción caducó el {expiry}."),
        "suspended": ("Acceso suspendido", "Tu suscripción caducó el {expiry}: renueva "
                                           "para recuperar el acceso."),
        "user_renewal_paid": ("Renovación confirmada", "Tu suscripción vence ahora el {expiry}."),
        "user_library_given": ("Nuevas bibliotecas en Plex", "{titles}: hasta el {expiry} incluido."),
        "user_library_end": ("Acceso temporal a punto de terminar",
                             "{titles}: último día el {expiry}."),
        "manager_renewal_request": ("Solicitud de renovación",
                                    "{user_name} ha solicitado una renovación."),
        "manager_digest": ("Resumen de cobros", "Usuarios por cobrar: {count}."),
        "manager_trial_removal": ("Prueba caducada", "La prueba de {user_name} ha caducado: "
                                                     "sigue en el servidor de Plex."),
        "job_failed": ("Tarea automática fallida", "{job}: ha fallado."),
        "job_partial": ("Tarea automática con problemas", "{job}: terminada con problemas."),
        "broadcast": ("Aviso", "{message}"),
    },
    "pt": {
        "test": ("Notificação de teste", "As notificações funcionam neste dispositivo."),
        "soon": ("Prestes a expirar", "A sua subscrição expira dentro de {days} dias ({expiry})."),
        "tomorrow": ("Prestes a expirar", "A sua subscrição expira amanhã."),
        "today": ("Subscrição a expirar", "A sua subscrição expira hoje."),
        "overdue": ("Subscrição expirada", "A sua subscrição expirou em {expiry}."),
        "suspended": ("Acesso suspenso", "A sua subscrição expirou em {expiry}: renove "
                                         "para recuperar o acesso."),
        "user_renewal_paid": ("Renovação confirmada", "A sua subscrição expira agora em {expiry}."),
        "user_library_given": ("Novas bibliotecas no Plex", "{titles}: até {expiry} inclusive."),
        "user_library_end": ("Acesso temporário a terminar",
                             "{titles}: último dia em {expiry}."),
        "manager_renewal_request": ("Pedido de renovação", "{user_name} pediu uma renovação."),
        "manager_digest": ("Resumo de cobranças", "Utilizadores a cobrar: {count}."),
        "manager_trial_removal": ("Período experimental expirado",
                                  "O período experimental de {user_name} expirou: "
                                  "continua no servidor Plex."),
        "job_failed": ("Tarefa automática falhada", "{job}: falhou."),
        "job_partial": ("Tarefa automática com problemas", "{job}: concluída com problemas."),
        "broadcast": ("Comunicado", "{message}"),
    },
}

_URLS = {
    "manager_renewal_request": "/requests",
    "manager_trial_removal": "/users/{user_id}/subscription",
    "job_failed": "/settings?group=jobs",
    "job_partial": "/settings?group=jobs",
    "test": "/profile#push",
}


def _variant(type_: str, ctx: dict) -> str:
    if type_ not in ("user_expiry", "user_overdue"):
        return type_
    if ctx["days"] < 0:
        return "suspended" if ctx["suspended"] else "overdue"
    return {0: "today", 1: "tomorrow"}.get(ctx["days"], "soon")


def payload(type_: str, locale: str, ctx: dict) -> dict:
    """{title, body, url} from the same context the other channels get."""
    locale = locale if locale in _TEXTS else "en"
    values = {**ctx, "expiry": localize_iso(ctx.get("expiry_date", ""), locale)}
    if "libraries" in values:
        values["titles"] = ", ".join(values["libraries"])
    if "message" in values:
        text = " ".join(values["message"].split())
        if len(text) > BROADCAST_CHARS:
            text = text[:BROADCAST_CHARS].rstrip() + "…"
        values["message"] = text
    variant = _variant(type_, ctx)
    title, body = _TEXTS[locale][variant]
    title = ctx.get("subject") or title  # broadcasts only: written by hand, not a format
    return {"title": title, "body": body.format(**values),
            "url": _URLS.get(variant, "/").format(**values)}
