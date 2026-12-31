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
        "time_low": ("Poco tempo rimasto",
            "Ti restano {time_left} di visione."),
        "credit_over": ("Credito finito",
            "Hai consumato tutto il credito su {server_name}: "
            "ricarica per continuare."),
        "hours_over": ("Minuti finiti",
            "Hai consumato tutti i minuti di visualizzazione su {server_name}: "
            "rinnova per continuare."),
        "user_topup_paid": ("Ricarica confermata",
            "Le ore o il credito sono stati aggiunti: sono nella tua pagina."),
        "user_gift": ("Un regalo per te", "Hai del tempo in più, gratis: è nella tua pagina."),
        "user_library_given": ("Nuove librerie su Plex", "{titles}: fino al {expiry} compreso."),
        "user_library_end": ("Accesso temporaneo in scadenza",
                             "{titles}: ultimo giorno il {expiry}."),
        "manager_renewal_request": ("Richiesta di rinnovo", "{user_name} ha chiesto un rinnovo."),
        "manager_digest": ("Riepilogo incassi", "Utenti da incassare: {count}."),
        "manager_trial_removal": ("Da togliere dal server",
                                  "{user_name}: abbonamento scaduto, ancora sul server Plex."),
        "trial_ending": ("Prova in scadenza", "La tua prova finisce il {expiry}."),
        "trial_over": ("Prova finita", "La tua prova è finita il {expiry}."),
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
        "time_low": ("Running low",
            "You have {time_left} of viewing left."),
        "credit_over": ("Credit finished",
            "You have used all your credit on {server_name}: "
            "top up to go on."),
        "hours_over": ("Minutes finished",
            "You have used all your viewing minutes on {server_name}: "
            "renew to go on."),
        "user_topup_paid": ("Top-up confirmed",
            "The hours or credit have been added: see your page."),
        "user_gift": ("A gift for you", "You have more time, for free: see your page."),
        "user_library_given": ("New libraries on Plex", "{titles}: until {expiry} included."),
        "user_library_end": ("Temporary access ending",
                             "{titles}: last day {expiry}."),
        "manager_renewal_request": ("Renewal request", "{user_name} asked for a renewal."),
        "manager_digest": ("Collection digest", "Users to collect from: {count}."),
        "manager_trial_removal": ("Remove from the server",
                                  "{user_name}: subscription expired, still on the Plex server."),
        "trial_ending": ("Trial ending", "Your trial ends on {expiry}."),
        "trial_over": ("Trial over", "Your trial ended on {expiry}."),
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
        "time_low": ("Bientôt épuisé",
            "Il vous reste {time_left} de visionnage."),
        "credit_over": ("Crédit épuisé",
            "Vous avez utilisé tout votre crédit sur {server_name} : "
            "rechargez-le pour continuer."),
        "hours_over": ("Minutes épuisées",
            "Vous avez utilisé toutes vos minutes de visionnage sur {server_name} : "
            "renouvelez pour continuer."),
        "user_topup_paid": ("Recharge confirmée",
            "Les heures ou le crédit ont été ajoutés : voir votre page."),
        "user_gift": ("Un cadeau pour vous", "Vous avez du temps en plus, gratuitement : voir votre page."),
        "user_library_given": ("Nouvelles bibliothèques sur Plex", "{titles} : jusqu'au {expiry} inclus."),
        "user_library_end": ("Fin d'un accès temporaire",
                             "{titles} : dernier jour le {expiry}."),
        "manager_renewal_request": ("Demande de renouvellement",
                                    "{user_name} a demandé un renouvellement."),
        "manager_digest": ("Récapitulatif des encaissements",
                           "Utilisateurs à encaisser : {count}."),
        "manager_trial_removal": ("À retirer du serveur",
                                  "{user_name} : abonnement expiré, toujours sur le serveur Plex."),
        "trial_ending": ("Fin de l'essai", "Votre essai se termine le {expiry}."),
        "trial_over": ("Essai terminé", "Votre essai s'est terminé le {expiry}."),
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
        "time_low": ("Bald aufgebraucht",
            "Du kannst noch {time_left} schauen."),
        "credit_over": ("Guthaben aufgebraucht",
            "Du hast dein ganzes Guthaben auf {server_name} verbraucht: "
            "Lade es auf, um weiterzumachen."),
        "hours_over": ("Minuten aufgebraucht",
            "Du hast alle deine Sehminuten auf {server_name} verbraucht: "
            "Verlängere, um weiterzumachen."),
        "user_topup_paid": ("Aufladung bestätigt",
            "Die Stunden oder das Guthaben wurden hinzugefügt: siehe deine Seite."),
        "user_gift": ("Ein Geschenk für dich", "Du hast mehr Zeit, kostenlos: siehe deine Seite."),
        "user_library_given": ("Neue Bibliotheken auf Plex", "{titles}: bis einschließlich {expiry}."),
        "user_library_end": ("Befristeter Zugang endet",
                             "{titles}: letzter Tag am {expiry}."),
        "manager_renewal_request": ("Verlängerungsanfrage",
                                    "{user_name} möchte das Abo verlängern."),
        "manager_digest": ("Zahlungsübersicht", "Benutzer, bei denen zu kassieren ist: {count}."),
        "manager_trial_removal": ("Vom Server entfernen",
                                  "{user_name}: Abo abgelaufen, noch auf dem Plex-Server."),
        "trial_ending": ("Test endet bald", "Dein Testzugang endet am {expiry}."),
        "trial_over": ("Test beendet", "Dein Testzugang ist am {expiry} abgelaufen."),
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
        "time_low": ("Queda poco",
            "Te quedan {time_left} de visualización."),
        "credit_over": ("Crédito agotado",
            "Has consumido todo el crédito en {server_name}: "
            "recárgalo para continuar."),
        "hours_over": ("Minutos agotados",
            "Has consumido todos los minutos de visualización en {server_name}: "
            "renueva para continuar."),
        "user_topup_paid": ("Recarga confirmada",
            "Las horas o el crédito se han añadido: míralo en tu página."),
        "user_gift": ("Un regalo para ti", "Tienes más tiempo, gratis: míralo en tu página."),
        "user_library_given": ("Nuevas bibliotecas en Plex", "{titles}: hasta el {expiry} incluido."),
        "user_library_end": ("Acceso temporal a punto de terminar",
                             "{titles}: último día el {expiry}."),
        "manager_renewal_request": ("Solicitud de renovación",
                                    "{user_name} ha solicitado una renovación."),
        "manager_digest": ("Resumen de cobros", "Usuarios por cobrar: {count}."),
        "manager_trial_removal": ("Quitar del servidor",
                                  "{user_name}: suscripción caducada, sigue en el servidor de Plex."),
        "trial_ending": ("Prueba a punto de terminar", "Tu prueba termina el {expiry}."),
        "trial_over": ("Prueba terminada", "Tu prueba terminó el {expiry}."),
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
        "time_low": ("Resta pouco",
            "Restam-lhe {time_left} de visualização."),
        "credit_over": ("Crédito terminado",
            "Utilizou todo o crédito em {server_name}: "
            "carregue-o para continuar."),
        "hours_over": ("Minutos terminados",
            "Utilizou todos os minutos de visualização em {server_name}: "
            "renove para continuar."),
        "user_topup_paid": ("Carregamento confirmado",
            "As horas ou o crédito foram adicionados: veja na sua página."),
        "user_gift": ("Um presente para si", "Tem mais tempo, grátis: veja na sua página."),
        "user_library_given": ("Novas bibliotecas no Plex", "{titles}: até {expiry} inclusive."),
        "user_library_end": ("Acesso temporário a terminar",
                             "{titles}: último dia em {expiry}."),
        "manager_renewal_request": ("Pedido de renovação", "{user_name} pediu uma renovação."),
        "manager_digest": ("Resumo de cobranças", "Utilizadores a cobrar: {count}."),
        "manager_trial_removal": ("Remover do servidor",
                                  "{user_name}: subscrição expirada, continua no servidor Plex."),
        "trial_ending": ("Experiência a terminar", "O seu período experimental termina em {expiry}."),
        "trial_over": ("Experiência terminada", "O seu período experimental terminou em {expiry}."),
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
    if type_ == "user_time_low":
        return "time_low"
    if type_ == "user_time_over":
        return "credit_over" if ctx["credit"] else "hours_over"
    if type_ in ("user_trial_expiry", "user_trial_overdue"):
        return "trial_over" if ctx["days"] < 0 else "trial_ending"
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
