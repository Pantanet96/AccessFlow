"""Built-in message texts in French, German, Spanish and Portuguese.

Same keys and variables as DEFAULTS in notification_templates, which merges
these in; Italian and English live there. Telegram texts are MarkdownV2.
"""

TEXTS: dict[str, dict[tuple[str, str], str]] = {
    "fr": {
        ("user_expiry", "email_subject"):
            "Votre abonnement {{ plan_name }} expire dans {{ days }} jour(s)",
        ("user_expiry", "email_html"): (
            "<p>Bonjour {{ name|e }},</p>"
            "<p>votre abonnement <strong>{{ plan_name|e }}</strong> expire "
            "dans {{ days }} jour(s).</p>"
            '{{ facts("Formule", plan_name, "Expire le", expiry_date|longdate,'
            ' "Jours restants", days) }}'
            "<p>Pour ne pas perdre l'accès, contactez votre responsable et renouvelez.</p>"
            '{{ button(site_url, "Voir votre abonnement") }}'
        ),
        ("user_expiry", "telegram"): (
            "⏳ Bonjour {{ name|tg }}\\! Votre *{{ plan_name|tg }}* expire le "
            "{{ expiry_date|tg }} \\(dans {{ days }} j\\)\\. "
            "Renouvelez auprès de votre responsable\\."
        ),
        ("manager_collect", "email_subject"):
            "À encaisser : {{ user_name }} — {{ plan_name }} expire dans {{ days }} jour(s)",
        ("manager_collect", "email_html"): (
            "<p>Bonjour {{ name|e }},</p>"
            "<p>il y a un paiement à encaisser auprès de "
            "<strong>{{ user_name|e }}</strong>.</p>"
            '{{ facts("Utilisateur", user_name, "Formule", plan_name,'
            ' "Expire le", expiry_date|longdate, "Montant", amount_eur|money) }}'
            '{{ button(site_url, "Ouvrir " ~ brand) }}'
        ),
        ("manager_collect", "telegram"): (
            "💶 *{{ user_name|tg }}* — {{ plan_name|tg }} expire le "
            "{{ expiry_date|tg }} \\(dans {{ days }} j\\)\\. "
            "Dû : *{{ amount_eur|tgmoney }}*\\. Encaissez et renouvelez\\."
        ),
        ("user_overdue", "email_subject"): (
            "{% if days == 0 %}Votre abonnement {{ plan_name }} expire aujourd'hui"
            "{% elif suspended %}Accès {{ plan_name }} suspendu"
            "{% else %}Votre abonnement {{ plan_name }} a expiré{% endif %}"
        ),
        ("user_overdue", "email_html"): (
            "<p>Bonjour {{ name|e }},</p>"
            "{% if days == 0 %}"
            '{{ notice("Votre abonnement expire aujourd\'hui.", "warn") }}'
            '{{ facts("Formule", plan_name, "Expire le", expiry_date|longdate) }}'
            "<p>Renouvelez dès maintenant auprès de votre responsable pour garder votre "
            "accès.</p>"
            "{% elif suspended %}"
            '{{ notice("Votre accès est suspendu : l\'abonnement a expiré.", "stop") }}'
            '{{ facts("Formule", plan_name, "Expiré le", expiry_date|longdate) }}'
            "<p>Renouvelez auprès de votre responsable pour le rétablir.</p>"
            "{% else %}"
            '{{ notice("Abonnement expiré. Il vous reste " ~ grace_left ~'
            ' " jour(s) avant la suspension.", "warn") }}'
            '{{ facts("Formule", plan_name, "Expiré le", expiry_date|longdate) }}'
            "<p>Renouvelez dès maintenant auprès de votre responsable pour garder "
            "votre accès.</p>"
            "{% endif %}"
            '{{ button(site_url, "Voir votre abonnement") }}'
        ),
        ("user_overdue", "telegram"): (
            "{% if days == 0 %}⏳ Bonjour {{ name|tg }}, votre *{{ plan_name|tg }}* expire "
            "aujourd'hui\\. Renouvelez maintenant\\."
            "{% elif suspended %}🚫 Bonjour {{ name|tg }}, votre *{{ plan_name|tg }}* a "
            "expiré et l'accès est suspendu\\. Renouvelez pour le rétablir\\."
            "{% else %}⚠️ Bonjour {{ name|tg }}, *{{ plan_name|tg }}* a expiré le "
            "{{ expiry_date|tg }}\\. Tolérance : {{ grace_left }} j\\. "
            "Renouvelez maintenant\\.{% endif %}"
        ),
        ("manager_overdue", "email_subject"):
            "À encaisser : {{ user_name }} — {{ plan_name }} expiré",
        ("manager_overdue", "email_html"): (
            "<p>Bonjour {{ name|e }},</p>"
            '{{ notice("Abonnement expiré : l\'accès de " ~ user_name ~ '
            '" va bientôt être suspendu.", "warn") }}'
            '{{ facts("Utilisateur", user_name, "Formule", plan_name,'
            ' "Expiré le", expiry_date|longdate, "Montant", amount_eur|money) }}'
            '{{ button(site_url, "Ouvrir " ~ brand) }}'
        ),
        ("manager_overdue", "telegram"): (
            "💶 *{{ user_name|tg }}* — {{ plan_name|tg }} a expiré le "
            "{{ expiry_date|tg }}\\. Dû : *{{ amount_eur|tgmoney }}*\\. "
            "Encaissez et renouvelez\\."
        ),
        ("manager_digest", "email_subject"):
            "À encaisser : {{ count }} abonnement(s) d'ici {{ window_days }} jours",
        ("manager_digest", "email_html"): (
            "<p>Bonjour {{ name|e }},</p>"
            "<p>vous avez <strong>{{ count }}</strong> abonnement(s) à encaisser dans les "
            "{{ window_days }} prochains jours.</p>"
            "{{ rows(items[:40]) }}"
            "{% if count > 40 %}<p>…et {{ count - 40 }} autres. Ouvrez {{ brand }} pour "
            "tous les voir.</p>{% endif %}"
            '{{ facts("Total à encaisser", total_eur|money) }}'
            '{{ button(site_url, "Ouvrir " ~ brand) }}'
        ),
        ("manager_digest", "telegram"): (
            "💶 Bonjour {{ name|tg }}, {{ count }} à encaisser d'ici {{ window_days }} jours :\n"
            "{% for it in items[:25] %}• {{ it.user_name|tg }} — {{ it.plan_name|tg }} · "
            "{{ it.expiry_date|tg }} · {{ it.amount_eur|tgmoney }}\n{% endfor %}"
            "{% if count > 25 %}\\+{{ count - 25 }} non affichés\n{% endif %}"
            "Total : *{{ total_eur|tgmoney }}*"
        ),
        ("user_trial_expiry", "email_subject"): (
            "Votre essai se termine dans {{ days }} jour(s)"
        ),
        ("user_trial_expiry", "email_html"): (
            "<p>Bonjour {{ name|e }},</p><p>votre essai se termine le <strong>"
            "{{ expiry_date|longdate }}</strong>.</p>{% if offers %}<p>Voici les prix :"
            "{% for o in offers %}<br>• {{ o.name|e }}: <strong>{{ o.amount_eur|money }}"
            "</strong>{% endfor %}</p>{% endif %}<p>Si vous souhaitez continuer, écrivez à "
            'votre responsable.</p>{{ button(site_url, "Ouvrir " ~ brand) }}'
        ),
        ("user_trial_expiry", "telegram"): (
            "⏳ Bonjour {{ name|tg }}, votre essai se termine le {{ expiry_date|tg }}\\."
            "{% if offers %}\nVoici les prix :{% for o in offers %}\n• {{ o.name|tg }}: *"
            "{{ o.amount_eur|tgmoney }}*{% endfor %}{% endif %}\nSi vous souhaitez "
            "continuer, écrivez à votre responsable\\."
        ),
        ("user_trial_overdue", "email_subject"): (
            "{% if days == 0 %}Votre essai se termine aujourd'hui{% else %}Votre essai est "
            "terminé{% endif %}"
        ),
        ("user_trial_overdue", "email_html"): (
            "<p>Bonjour {{ name|e }},</p>{% if days == 0 %}<p>votre essai se termine "
            "aujourd'hui.</p>{% elif suspended %}"
            "{{ notice(\"Votre essai est terminé et l'accès est suspendu.\", \"stop\") }}"
            "{% else %}"
            '{{ notice("Votre essai est terminé. Il vous reste " ~ grace_left ~ " jour(s) avant la suspension.", "warn") }}'
            "{% endif %}{% if offers %}<p>Voici les prix :{% for o in offers %}<br>• "
            "{{ o.name|e }}: <strong>{{ o.amount_eur|money }}</strong>{% endfor %}</p>"
            "{% endif %}<p>Si vous souhaitez continuer, écrivez à votre responsable.</p>"
            '{{ button(site_url, "Ouvrir " ~ brand) }}'
        ),
        ("user_trial_overdue", "telegram"): (
            "{% if days == 0 %}⏳ Bonjour {{ name|tg }}, votre essai se termine "
            "aujourd'hui\\.{% elif suspended %}🚫 Bonjour {{ name|tg }}, votre essai est "
            "terminé et l'accès est suspendu\\.{% else %}⚠️ Bonjour {{ name|tg }}, votre "
            "essai est terminé\\. Il vous reste {{ grace_left }} jour\\(s\\) avant la "
            "suspension\\.{% endif %}{% if offers %}\nVoici les prix :{% for o in offers %}"
            "\n• {{ o.name|tg }}: *{{ o.amount_eur|tgmoney }}*{% endfor %}{% endif %}\nSi "
            "vous souhaitez continuer, écrivez à votre responsable\\."
        ),
        ("manager_trial_removal", "email_subject"): (
            "À retirer du serveur : {{ user_name }}"
        ),
        ("manager_trial_removal", "email_html"): (
            "<p>Bonjour {{ name|e }},</p>"
            "{{ notice(\"L'abonnement de \" ~ user_name ~ \" a expiré le \" ~ (expiry_date|longdate) ~ \" et n'a pas été renouvelé.\", \"warn\") }}"
            '{{ facts("Utilisateur", user_name, "Formule", plan_name, "Expiré le", expiry_date|longdate) }}'
            "<p>Les bibliothèques sont déjà masquées, mais l'utilisateur est toujours sur "
            "le serveur Plex. S'il ne renouvelle pas, un administrateur peut l'en retirer "
            "depuis l'accueil ou avec <strong>Retirer de Plex</strong> sur sa page.</p>"
            '{{ button(site_url, "Ouvrir " ~ brand) }}'
        ),
        ("manager_trial_removal", "telegram"): (
            "🧹 *{{ user_name|tg }}* — expiré le {{ expiry_date|tg }} et non renouvelé\\. "
            "Toujours sur le serveur Plex : sans renouvellement, il faut l'en retirer\\."
        ),
        ("manager_renewal_request", "email_subject"):
            "{{ user_name }} a demandé le renouvellement",
        ("manager_renewal_request", "email_html"): (
            "<p>Bonjour {{ name|e }},</p>"
            "<p><strong>{{ user_name|e }}</strong> a demandé le renouvellement de "
            "son abonnement.</p>"
            '{{ facts("Formule", plan_name, "Périodes", periods, "Montant", amount_eur|money,'
            ' "Note", note or "—", "Échéance actuelle", expiry_date|longdate) }}'
            "<p>Quand vous avez reçu le paiement, marquez-le comme payé : l'échéance n'est "
            "prolongée qu'à ce moment-là.</p>"
            '{{ button(site_url ~ "/requests", "Ouvrir les demandes") }}'
        ),
        ("manager_renewal_request", "telegram"): (
            "🔔 *{{ user_name|tg }}* a demandé le renouvellement de {{ plan_name|tg }}"
            "{% if periods > 1 %} pour {{ periods }} périodes{% endif %} : "
            "*{{ amount_eur|tgmoney }}*\\."
            "{% if note +%}\nNote : {{ note|tg }}{% endif +%}"
            "\nAprès le paiement, marquez\\-le comme payé\\."
        ),
        ("user_renewal_paid", "email_subject"):
            "Paiement enregistré : {{ plan_name }} actif jusqu'au {{ expiry_date|longdate }}",
        ("user_renewal_paid", "email_html"): (
            "<p>Bonjour {{ name|e }},</p>"
            "<p>votre paiement a été enregistré et votre abonnement est renouvelé. Merci !</p>"
            '{{ facts("Formule", plan_name, "Montant", amount_eur|money,'
            ' "Nouvelle échéance", expiry_date|longdate) }}'
            '{{ button(site_url, "Ouvrir " ~ brand) }}'
        ),
        ("user_renewal_paid", "telegram"): (
            "✅ Paiement enregistré, {{ name|tg }}\\! *{{ plan_name|tg }}* est actif jusqu'au "
            "*{{ expiry_date|longdate|tg }}*\\."
        ),
        ("user_library_given", "email_subject"):
            "{{ libraries|join(', ') }} : accès jusqu'au {{ expiry_date|longdate }}",
        ("user_library_given", "email_html"): (
            "<p>Bonjour {{ name|e }},</p>"
            "<p>pendant quelque temps, vous avez des bibliothèques en plus sur Plex, "
            "en complément de celles que vous voyez déjà. Bon visionnage.</p>"
            '{{ facts("Bibliothèques", libraries|join(", "), "Dernier jour", expiry_date|longdate) }}'
            '{{ button(site_url, "Ouvrir " ~ brand) }}'
        ),
        ("user_library_given", "telegram"): (
            "🎁 {{ name|tg }}, vous avez accès à *{{ libraries|join(', ')|tg }}* jusqu'au "
            "*{{ expiry_date|longdate|tg }}* inclus\\. Bon visionnage\\."
        ),
        ("user_library_end", "email_subject"):
            "{{ libraries|join(', ') }} : accès jusqu'au {{ expiry_date|longdate }}",
        ("user_library_end", "email_html"): (
            "<p>Bonjour {{ name|e }},</p>"
            "<p>votre accès temporaire à ces bibliothèques se termine bientôt. Dès le lendemain, "
            "vous ne les verrez plus sur Plex ; les autres restent telles quelles.</p>"
            '{{ facts("Bibliothèques", libraries|join(", "), "Dernier jour", expiry_date|longdate) }}'
            '{{ button(site_url, "Ouvrir " ~ brand) }}'
        ),
        ("user_library_end", "telegram"): (
            "⏳ {{ name|tg }}, votre accès temporaire à *{{ libraries|join(', ')|tg }}* se termine le "
            "*{{ expiry_date|longdate|tg }}*\\. Les autres bibliothèques restent telles quelles\\."
        ),
        ("welcome", "email_subject"): "Bienvenue dans {{ plan_name }}",
        ("welcome", "email_html"): (
            "<p>Bonjour {{ name|e }},</p>"
            "<p>votre accès est actif. Bon visionnage.</p>"
            '{{ facts("Formule", plan_name, "Échéance", expiry_date|longdate) }}'
            '{{ button(public_url, "Demander des films et séries") }}'
            "{% if telegram_link %}<p>Vous voulez aussi les rappels sur Telegram ?</p>"
            '{{ button(telegram_link, "Connecter le bot") }}{% endif %}'
        ),
        ("welcome", "telegram"): (
            "🎉 Bonjour {{ name|tg }}\\! Votre *{{ plan_name|tg }}* est actif "
            "\\(échéance : {{ expiry_date|tg }}\\)\\."
            "{% if public_url +%}\nDemandes : {{ public_url|tg }}{% endif %}"
        ),
        ("invite", "email_subject"):
            "Invitation à accéder au serveur Plex de {{ inviter_name }}",
        ("invite", "email_html"): (
            "<p>Bonjour {{ name|e }},</p>"
            "<p><strong>{{ inviter_name|e }}</strong> vous invite à accéder à son "
            "serveur Plex.</p>"
            '{{ facts("Bibliothèques", libraries|join(", ") if libraries else "toutes",'
            ' "Formule", plan_name or "-",'
            ' "Invitation valable jusqu\'au", expires_date|longdate if expires_date else "-") }}'
            '{{ notice("Utilisez toujours l\'adresse " ~ email ~ " : avec une autre adresse,"'
            ' " l\'accès ne sera pas reconnu.", "warn") }}'
            "<p><strong>Si vous avez déjà un compte Plex</strong></p>"
            "<ol>"
            "<li>Ouvrez l'e-mail de Plex et acceptez le partage "
            "(ou allez sur <a href=\"https://app.plex.tv\">app.plex.tv</a>).</li>"
            "<li>Revenez ici et connectez-vous avec votre compte Plex.</li>"
            "</ol>"
            "<p><strong>Si vous n'avez pas encore de compte Plex</strong></p>"
            "<ol>"
            "<li>Créez un compte gratuit sur <a href=\"https://www.plex.tv\">plex.tv</a> "
            "avec l'adresse {{ email|e }}.</li>"
            "<li>Ouvrez l'e-mail de Plex et acceptez le partage.</li>"
            "<li>Revenez ici et connectez-vous avec votre compte Plex.</li>"
            "</ol>"
            '{{ button(login_url, "Se connecter avec Plex") }}'
        ),
    },
    "de": {
        ("user_expiry", "email_subject"):
            "Dein Abo {{ plan_name }} läuft in {{ days }} Tag(en) ab",
        ("user_expiry", "email_html"): (
            "<p>Hallo {{ name|e }},</p>"
            "<p>dein Abo <strong>{{ plan_name|e }}</strong> läuft in {{ days }} "
            "Tag(en) ab.</p>"
            '{{ facts("Tarif", plan_name, "Läuft ab am", expiry_date|longdate,'
            ' "Verbleibende Tage", days) }}'
            "<p>Damit du den Zugang behältst, wende dich an deinen Ansprechpartner und "
            "verlängere.</p>"
            '{{ button(site_url, "Abo ansehen") }}'
        ),
        ("user_expiry", "telegram"): (
            "⏳ Hallo {{ name|tg }}\\! Dein *{{ plan_name|tg }}* läuft am "
            "{{ expiry_date|tg }} ab \\(in {{ days }} T\\.\\)\\. "
            "Verlängere bei deinem Ansprechpartner\\."
        ),
        ("manager_collect", "email_subject"):
            "Kassieren: {{ user_name }} — {{ plan_name }} läuft in {{ days }} Tag(en) ab",
        ("manager_collect", "email_html"): (
            "<p>Hallo {{ name|e }},</p>"
            "<p>bei <strong>{{ user_name|e }}</strong> ist eine Zahlung zu kassieren.</p>"
            '{{ facts("Benutzer", user_name, "Tarif", plan_name,'
            ' "Läuft ab am", expiry_date|longdate, "Betrag", amount_eur|money) }}'
            '{{ button(site_url, brand ~ " öffnen") }}'
        ),
        ("manager_collect", "telegram"): (
            "💶 *{{ user_name|tg }}* — {{ plan_name|tg }} läuft am {{ expiry_date|tg }} ab "
            "\\(in {{ days }} T\\.\\)\\. Offen: *{{ amount_eur|tgmoney }}*\\. "
            "Kassieren und verlängern\\."
        ),
        ("user_overdue", "email_subject"): (
            "{% if days == 0 %}Dein Abo {{ plan_name }} läuft heute ab"
            "{% elif suspended %}Zugang {{ plan_name }} gesperrt"
            "{% else %}Dein Abo {{ plan_name }} ist abgelaufen{% endif %}"
        ),
        ("user_overdue", "email_html"): (
            "<p>Hallo {{ name|e }},</p>"
            "{% if days == 0 %}"
            '{{ notice("Dein Abo läuft heute ab.", "warn") }}'
            '{{ facts("Tarif", plan_name, "Läuft ab am", expiry_date|longdate) }}'
            "<p>Verlängere jetzt bei deinem Ansprechpartner, um den Zugang zu behalten.</p>"
            "{% elif suspended %}"
            '{{ notice("Dein Zugang ist gesperrt: Das Abo ist abgelaufen.", "stop") }}'
            '{{ facts("Tarif", plan_name, "Abgelaufen am", expiry_date|longdate) }}'
            "<p>Verlängere bei deinem Ansprechpartner, um ihn wieder freizuschalten.</p>"
            "{% else %}"
            '{{ notice("Abo abgelaufen. Dir bleiben noch " ~ grace_left ~'
            ' " Tag(e) bis zur Sperrung.", "warn") }}'
            '{{ facts("Tarif", plan_name, "Abgelaufen am", expiry_date|longdate) }}'
            "<p>Verlängere jetzt bei deinem Ansprechpartner, um den Zugang zu behalten.</p>"
            "{% endif %}"
            '{{ button(site_url, "Abo ansehen") }}'
        ),
        ("user_overdue", "telegram"): (
            "{% if days == 0 %}⏳ Hallo {{ name|tg }}, dein *{{ plan_name|tg }}* läuft heute ab\\."
            " Verlängere jetzt\\."
            "{% elif suspended %}🚫 Hallo {{ name|tg }}, dein *{{ plan_name|tg }}* ist "
            "abgelaufen und der Zugang ist gesperrt\\. Verlängere, um ihn wieder "
            "freizuschalten\\."
            "{% else %}⚠️ Hallo {{ name|tg }}, *{{ plan_name|tg }}* ist am "
            "{{ expiry_date|tg }} abgelaufen\\. Kulanz: {{ grace_left }} T\\. "
            "Verlängere jetzt\\.{% endif %}"
        ),
        ("manager_overdue", "email_subject"):
            "Kassieren: {{ user_name }} — {{ plan_name }} abgelaufen",
        ("manager_overdue", "email_html"): (
            "<p>Hallo {{ name|e }},</p>"
            '{{ notice("Abo abgelaufen: Der Zugang von " ~ user_name ~ '
            '" wird bald gesperrt.", "warn") }}'
            '{{ facts("Benutzer", user_name, "Tarif", plan_name,'
            ' "Abgelaufen am", expiry_date|longdate, "Betrag", amount_eur|money) }}'
            '{{ button(site_url, brand ~ " öffnen") }}'
        ),
        ("manager_overdue", "telegram"): (
            "💶 *{{ user_name|tg }}* — {{ plan_name|tg }} ist am {{ expiry_date|tg }} "
            "abgelaufen\\. Offen: *{{ amount_eur|tgmoney }}*\\. Kassieren und verlängern\\."
        ),
        ("manager_digest", "email_subject"):
            "Zu kassieren: {{ count }} Abo(s) in den nächsten {{ window_days }} Tagen",
        ("manager_digest", "email_html"): (
            "<p>Hallo {{ name|e }},</p>"
            "<p>in den nächsten {{ window_days }} Tagen sind <strong>{{ count }}</strong> "
            "Abo(s) zu kassieren.</p>"
            "{{ rows(items[:40]) }}"
            "{% if count > 40 %}<p>…und {{ count - 40 }} weitere. Öffne {{ brand }}, um alle "
            "zu sehen.</p>{% endif %}"
            '{{ facts("Insgesamt zu kassieren", total_eur|money) }}'
            '{{ button(site_url, brand ~ " öffnen") }}'
        ),
        ("manager_digest", "telegram"): (
            "💶 Hallo {{ name|tg }}, {{ count }} zu kassieren in den nächsten "
            "{{ window_days }} Tagen:\n"
            "{% for it in items[:25] %}• {{ it.user_name|tg }} — {{ it.plan_name|tg }} · "
            "{{ it.expiry_date|tg }} · {{ it.amount_eur|tgmoney }}\n{% endfor %}"
            "{% if count > 25 %}\\+{{ count - 25 }} nicht angezeigt\n{% endif %}"
            "Gesamt: *{{ total_eur|tgmoney }}*"
        ),
        ("user_trial_expiry", "email_subject"): (
            "Dein Testzugang endet in {{ days }} Tag(en)"
        ),
        ("user_trial_expiry", "email_html"): (
            "<p>Hallo {{ name|e }},</p><p>dein Testzugang endet am <strong>"
            "{{ expiry_date|longdate }}</strong>.</p>{% if offers %}<p>Das sind die Preise:"
            "{% for o in offers %}<br>• {{ o.name|e }}: <strong>{{ o.amount_eur|money }}"
            "</strong>{% endfor %}</p>{% endif %}<p>Wenn du weitermachen möchtest, schreib "
            'deinem Ansprechpartner.</p>{{ button(site_url, brand ~ " öffnen") }}'
        ),
        ("user_trial_expiry", "telegram"): (
            "⏳ Hallo {{ name|tg }}, dein Testzugang endet am {{ expiry_date|tg }}\\."
            "{% if offers %}\nDas sind die Preise:{% for o in offers %}\n• {{ o.name|tg }}"
            ": *{{ o.amount_eur|tgmoney }}*{% endfor %}{% endif %}\nWenn du weitermachen "
            "möchtest, schreib deinem Ansprechpartner\\."
        ),
        ("user_trial_overdue", "email_subject"): (
            "{% if days == 0 %}Dein Testzugang endet heute{% else %}Dein Testzugang ist "
            "abgelaufen{% endif %}"
        ),
        ("user_trial_overdue", "email_html"): (
            "<p>Hallo {{ name|e }},</p>{% if days == 0 %}<p>dein Testzugang endet "
            "heute.</p>{% elif suspended %}"
            '{{ notice("Dein Testzugang ist abgelaufen und der Zugang ist gesperrt.", "stop") }}'
            "{% else %}"
            '{{ notice("Dein Testzugang ist abgelaufen. Dir bleiben noch " ~ grace_left ~ " Tag(e) bis zur Sperrung.", "warn") }}'
            "{% endif %}{% if offers %}<p>Das sind die Preise:{% for o in offers %}<br>• "
            "{{ o.name|e }}: <strong>{{ o.amount_eur|money }}</strong>{% endfor %}</p>"
            "{% endif %}<p>Wenn du weitermachen möchtest, schreib deinem "
            'Ansprechpartner.</p>{{ button(site_url, brand ~ " öffnen") }}'
        ),
        ("user_trial_overdue", "telegram"): (
            "{% if days == 0 %}⏳ Hallo {{ name|tg }}, dein Testzugang endet heute\\."
            "{% elif suspended %}🚫 Hallo {{ name|tg }}, dein Testzugang ist abgelaufen und "
            "der Zugang ist gesperrt\\.{% else %}⚠️ Hallo {{ name|tg }}, dein Testzugang "
            "ist abgelaufen\\. Dir bleiben noch {{ grace_left }} Tag\\(e\\) bis zur "
            "Sperrung\\.{% endif %}{% if offers %}\nDas sind die Preise:"
            "{% for o in offers %}\n• {{ o.name|tg }}: *{{ o.amount_eur|tgmoney }}*"
            "{% endfor %}{% endif %}\nWenn du weitermachen möchtest, schreib deinem "
            "Ansprechpartner\\."
        ),
        ("manager_trial_removal", "email_subject"): (
            "Vom Server entfernen: {{ user_name }}"
        ),
        ("manager_trial_removal", "email_html"): (
            "<p>Hallo {{ name|e }},</p>"
            '{{ notice("Das Abo von " ~ user_name ~ " ist am " ~ (expiry_date|longdate) ~ " abgelaufen und wurde nicht verlängert.", "warn") }}'
            '{{ facts("Benutzer", user_name, "Tarif", plan_name, "Abgelaufen am", expiry_date|longdate) }}'
            "<p>Die Bibliotheken sind bereits ausgeblendet, aber der Benutzer ist noch auf "
            "dem Plex-Server. Ohne Verlängerung kann ein Administrator ihn auf der "
            "Startseite oder mit <strong>Von Plex entfernen</strong> auf seiner Seite "
            'entfernen.</p>{{ button(site_url, brand ~ " öffnen") }}'
        ),
        ("manager_trial_removal", "telegram"): (
            "🧹 *{{ user_name|tg }}* — am {{ expiry_date|tg }} abgelaufen und nicht "
            "verlängert\\. Noch auf dem Plex\\-Server: ohne Verlängerung bitte entfernen\\."
        ),
        ("manager_renewal_request", "email_subject"):
            "{{ user_name }} möchte verlängern",
        ("manager_renewal_request", "email_html"): (
            "<p>Hallo {{ name|e }},</p>"
            "<p><strong>{{ user_name|e }}</strong> möchte das Abo verlängern.</p>"
            '{{ facts("Tarif", plan_name, "Zeiträume", periods, "Betrag", amount_eur|money,'
            ' "Notiz", note or "—", "Aktueller Ablauf", expiry_date|longdate) }}'
            "<p>Wenn du die Zahlung erhalten hast, markiere sie als bezahlt: Erst dann wird "
            "das Abo verlängert.</p>"
            '{{ button(site_url ~ "/requests", "Anfragen öffnen") }}'
        ),
        ("manager_renewal_request", "telegram"): (
            "🔔 *{{ user_name|tg }}* möchte {{ plan_name|tg }} verlängern"
            "{% if periods > 1 %}, {{ periods }} Zeiträume{% endif %}: "
            "*{{ amount_eur|tgmoney }}*\\."
            "{% if note +%}\nNotiz: {{ note|tg }}{% endif +%}"
            "\nNach der Zahlung bitte als bezahlt markieren\\."
        ),
        ("user_renewal_paid", "email_subject"):
            "Zahlung verbucht: {{ plan_name }} aktiv bis {{ expiry_date|longdate }}",
        ("user_renewal_paid", "email_html"): (
            "<p>Hallo {{ name|e }},</p>"
            "<p>deine Zahlung wurde verbucht und dein Abo ist verlängert. Danke!</p>"
            '{{ facts("Tarif", plan_name, "Betrag", amount_eur|money,'
            ' "Neues Ablaufdatum", expiry_date|longdate) }}'
            '{{ button(site_url, brand ~ " öffnen") }}'
        ),
        ("user_renewal_paid", "telegram"): (
            "✅ Zahlung verbucht, {{ name|tg }}\\! *{{ plan_name|tg }}* ist aktiv bis "
            "*{{ expiry_date|longdate|tg }}*\\."
        ),
        ("user_library_given", "email_subject"):
            "{{ libraries|join(', ') }}: Zugang bis {{ expiry_date|longdate }}",
        ("user_library_given", "email_html"): (
            "<p>Hallo {{ name|e }},</p>"
            "<p>für eine Weile hast du auf Plex zusätzliche Bibliotheken, ergänzend "
            "zu denen, die du schon siehst. Viel Spaß beim Schauen.</p>"
            '{{ facts("Bibliotheken", libraries|join(", "), "Letzter Tag", expiry_date|longdate) }}'
            '{{ button(site_url, brand ~ " öffnen") }}'
        ),
        ("user_library_given", "telegram"): (
            "🎁 {{ name|tg }}, du hast Zugang zu *{{ libraries|join(', ')|tg }}* bis einschließlich "
            "*{{ expiry_date|longdate|tg }}*\\. Viel Spaß beim Schauen\\."
        ),
        ("user_library_end", "email_subject"):
            "{{ libraries|join(', ') }}: Zugang bis {{ expiry_date|longdate }}",
        ("user_library_end", "email_html"): (
            "<p>Hallo {{ name|e }},</p>"
            "<p>dein befristeter Zugang zu diesen Bibliotheken endet bald. Ab dem Tag danach "
            "siehst du sie auf Plex nicht mehr; die anderen bleiben, wie sie sind.</p>"
            '{{ facts("Bibliotheken", libraries|join(", "), "Letzter Tag", expiry_date|longdate) }}'
            '{{ button(site_url, brand ~ " öffnen") }}'
        ),
        ("user_library_end", "telegram"): (
            "⏳ {{ name|tg }}, dein befristeter Zugang zu *{{ libraries|join(', ')|tg }}* endet am "
            "*{{ expiry_date|longdate|tg }}*\\. Die anderen Bibliotheken bleiben, wie sie sind\\."
        ),
        ("welcome", "email_subject"): "Willkommen bei {{ plan_name }}",
        ("welcome", "email_html"): (
            "<p>Hallo {{ name|e }},</p>"
            "<p>dein Zugang ist aktiv. Viel Spaß beim Schauen.</p>"
            '{{ facts("Tarif", plan_name, "Ablauf", expiry_date|longdate) }}'
            '{{ button(public_url, "Filme und Serien anfragen") }}'
            "{% if telegram_link %}<p>Möchtest du Erinnerungen auch per Telegram?</p>"
            '{{ button(telegram_link, "Bot verbinden") }}{% endif %}'
        ),
        ("welcome", "telegram"): (
            "🎉 Hallo {{ name|tg }}\\! Dein *{{ plan_name|tg }}* ist aktiv "
            "\\(Ablauf: {{ expiry_date|tg }}\\)\\."
            "{% if public_url +%}\nAnfragen: {{ public_url|tg }}{% endif %}"
        ),
        ("invite", "email_subject"):
            "Einladung zum Plex-Server von {{ inviter_name }}",
        ("invite", "email_html"): (
            "<p>Hallo {{ name|e }},</p>"
            "<p><strong>{{ inviter_name|e }}</strong> hat dich zum eigenen "
            "Plex-Server eingeladen.</p>"
            '{{ facts("Bibliotheken", libraries|join(", ") if libraries else "alle",'
            ' "Tarif", plan_name or "-",'
            ' "Einladung gültig bis", expires_date|longdate if expires_date else "-") }}'
            '{{ notice("Verwende immer die Adresse " ~ email ~ ": Mit einer anderen Adresse"'
            ' " wird dein Zugang nicht erkannt.", "warn") }}'
            "<p><strong>Wenn du schon ein Plex-Konto hast</strong></p>"
            "<ol>"
            "<li>Öffne die E-Mail von Plex und nimm die Freigabe an "
            "(oder gehe auf <a href=\"https://app.plex.tv\">app.plex.tv</a>).</li>"
            "<li>Komm hierher zurück und melde dich mit deinem Plex-Konto an.</li>"
            "</ol>"
            "<p><strong>Wenn du noch kein Plex-Konto hast</strong></p>"
            "<ol>"
            "<li>Erstelle ein kostenloses Konto auf <a href=\"https://www.plex.tv\">plex.tv</a> "
            "mit der Adresse {{ email|e }}.</li>"
            "<li>Öffne die E-Mail von Plex und nimm die Freigabe an.</li>"
            "<li>Komm hierher zurück und melde dich mit deinem Plex-Konto an.</li>"
            "</ol>"
            '{{ button(login_url, "Mit Plex anmelden") }}'
        ),
    },
    "es": {
        ("user_expiry", "email_subject"):
            "Tu suscripción {{ plan_name }} vence en {{ days }} día(s)",
        ("user_expiry", "email_html"): (
            "<p>Hola, {{ name|e }},</p>"
            "<p>tu suscripción <strong>{{ plan_name|e }}</strong> vence "
            "en {{ days }} día(s).</p>"
            '{{ facts("Plan", plan_name, "Vence el", expiry_date|longdate,'
            ' "Días restantes", days) }}'
            "<p>Para no quedarte sin acceso, contacta con tu responsable y renueva.</p>"
            '{{ button(site_url, "Ver tu suscripción") }}'
        ),
        ("user_expiry", "telegram"): (
            "⏳ ¡Hola, {{ name|tg }}\\! Tu *{{ plan_name|tg }}* vence el "
            "{{ expiry_date|tg }} \\(en {{ days }} d\\)\\. Renueva con tu responsable\\."
        ),
        ("manager_collect", "email_subject"):
            "Por cobrar: {{ user_name }} — {{ plan_name }} vence en {{ days }} día(s)",
        ("manager_collect", "email_html"): (
            "<p>Hola, {{ name|e }},</p>"
            "<p>hay un pago por cobrar de <strong>{{ user_name|e }}</strong>.</p>"
            '{{ facts("Usuario", user_name, "Plan", plan_name,'
            ' "Vence el", expiry_date|longdate, "Importe", amount_eur|money) }}'
            '{{ button(site_url, "Abrir " ~ brand) }}'
        ),
        ("manager_collect", "telegram"): (
            "💶 *{{ user_name|tg }}* — {{ plan_name|tg }} vence el {{ expiry_date|tg }} "
            "\\(en {{ days }} d\\)\\. A cobrar: *{{ amount_eur|tgmoney }}*\\. Cobra y renueva\\."
        ),
        ("user_overdue", "email_subject"): (
            "{% if days == 0 %}Tu suscripción {{ plan_name }} vence hoy"
            "{% elif suspended %}Acceso {{ plan_name }} suspendido"
            "{% else %}Tu suscripción {{ plan_name }} ha caducado{% endif %}"
        ),
        ("user_overdue", "email_html"): (
            "<p>Hola, {{ name|e }},</p>"
            "{% if days == 0 %}"
            '{{ notice("Tu suscripción vence hoy.", "warn") }}'
            '{{ facts("Plan", plan_name, "Vence el", expiry_date|longdate) }}'
            "<p>Renueva ahora con tu responsable para no perder el acceso.</p>"
            "{% elif suspended %}"
            '{{ notice("Tu acceso está suspendido: la suscripción ha caducado.", "stop") }}'
            '{{ facts("Plan", plan_name, "Caducó el", expiry_date|longdate) }}'
            "<p>Renueva con tu responsable para recuperarlo.</p>"
            "{% else %}"
            '{{ notice("Suscripción caducada. Te quedan " ~ grace_left ~'
            ' " día(s) antes de la suspensión.", "warn") }}'
            '{{ facts("Plan", plan_name, "Caducó el", expiry_date|longdate) }}'
            "<p>Renueva ahora con tu responsable para no perder el acceso.</p>"
            "{% endif %}"
            '{{ button(site_url, "Ver tu suscripción") }}'
        ),
        ("user_overdue", "telegram"): (
            "{% if days == 0 %}⏳ Hola, {{ name|tg }}: tu *{{ plan_name|tg }}* vence hoy\\. "
            "Renueva ahora\\."
            "{% elif suspended %}🚫 Hola, {{ name|tg }}: tu *{{ plan_name|tg }}* ha caducado y "
            "el acceso está suspendido\\. Renueva para recuperarlo\\."
            "{% else %}⚠️ Hola, {{ name|tg }}: *{{ plan_name|tg }}* caducó el "
            "{{ expiry_date|tg }}\\. Margen: {{ grace_left }} d\\. "
            "Renueva ahora\\.{% endif %}"
        ),
        ("manager_overdue", "email_subject"):
            "Por cobrar: {{ user_name }} — {{ plan_name }} caducado",
        ("manager_overdue", "email_html"): (
            "<p>Hola, {{ name|e }},</p>"
            '{{ notice("Suscripción caducada: el acceso de " ~ user_name ~ '
            '" está a punto de suspenderse.", "warn") }}'
            '{{ facts("Usuario", user_name, "Plan", plan_name,'
            ' "Caducó el", expiry_date|longdate, "Importe", amount_eur|money) }}'
            '{{ button(site_url, "Abrir " ~ brand) }}'
        ),
        ("manager_overdue", "telegram"): (
            "💶 *{{ user_name|tg }}* — {{ plan_name|tg }} caducó el {{ expiry_date|tg }}\\. "
            "A cobrar: *{{ amount_eur|tgmoney }}*\\. Cobra y renueva\\."
        ),
        ("manager_digest", "email_subject"):
            "Por cobrar: {{ count }} suscripción(es) en {{ window_days }} días",
        ("manager_digest", "email_html"): (
            "<p>Hola, {{ name|e }},</p>"
            "<p>tienes <strong>{{ count }}</strong> suscripción(es) por cobrar en los próximos "
            "{{ window_days }} días.</p>"
            "{{ rows(items[:40]) }}"
            "{% if count > 40 %}<p>…y {{ count - 40 }} más. Abre {{ brand }} para verlas "
            "todas.</p>{% endif %}"
            '{{ facts("Total por cobrar", total_eur|money) }}'
            '{{ button(site_url, "Abrir " ~ brand) }}'
        ),
        ("manager_digest", "telegram"): (
            "💶 Hola, {{ name|tg }}: {{ count }} por cobrar en {{ window_days }} días:\n"
            "{% for it in items[:25] %}• {{ it.user_name|tg }} — {{ it.plan_name|tg }} · "
            "{{ it.expiry_date|tg }} · {{ it.amount_eur|tgmoney }}\n{% endfor %}"
            "{% if count > 25 %}\\+{{ count - 25 }} no mostradas\n{% endif %}"
            "Total: *{{ total_eur|tgmoney }}*"
        ),
        ("user_trial_expiry", "email_subject"): (
            "Tu prueba termina en {{ days }} día(s)"
        ),
        ("user_trial_expiry", "email_html"): (
            "<p>Hola, {{ name|e }},</p><p>tu prueba termina el <strong>"
            "{{ expiry_date|longdate }}</strong>.</p>{% if offers %}<p>Estos son los "
            "precios:{% for o in offers %}<br>• {{ o.name|e }}: <strong>"
            "{{ o.amount_eur|money }}</strong>{% endfor %}</p>{% endif %}<p>Si quieres "
            "continuar, escribe a tu responsable.</p>"
            '{{ button(site_url, "Abrir " ~ brand) }}'
        ),
        ("user_trial_expiry", "telegram"): (
            "⏳ Hola, {{ name|tg }}, tu prueba termina el {{ expiry_date|tg }}\\."
            "{% if offers %}\nEstos son los precios:{% for o in offers %}\n• "
            "{{ o.name|tg }}: *{{ o.amount_eur|tgmoney }}*{% endfor %}{% endif %}\nSi "
            "quieres continuar, escribe a tu responsable\\."
        ),
        ("user_trial_overdue", "email_subject"): (
            "{% if days == 0 %}Tu prueba termina hoy{% else %}Tu prueba ha terminado"
            "{% endif %}"
        ),
        ("user_trial_overdue", "email_html"): (
            "<p>Hola, {{ name|e }},</p>{% if days == 0 %}<p>tu prueba termina hoy.</p>"
            "{% elif suspended %}"
            '{{ notice("Tu prueba ha terminado y el acceso está suspendido.", "stop") }}'
            "{% else %}"
            '{{ notice("Tu prueba ha terminado. Te quedan " ~ grace_left ~ " día(s) antes de la suspensión.", "warn") }}'
            "{% endif %}{% if offers %}<p>Estos son los precios:{% for o in offers %}<br>• "
            "{{ o.name|e }}: <strong>{{ o.amount_eur|money }}</strong>{% endfor %}</p>"
            "{% endif %}<p>Si quieres continuar, escribe a tu responsable.</p>"
            '{{ button(site_url, "Abrir " ~ brand) }}'
        ),
        ("user_trial_overdue", "telegram"): (
            "{% if days == 0 %}⏳ Hola, {{ name|tg }}, tu prueba termina hoy\\."
            "{% elif suspended %}🚫 Hola, {{ name|tg }}, tu prueba ha terminado y el acceso "
            "está suspendido\\.{% else %}⚠️ Hola, {{ name|tg }}, tu prueba ha terminado\\. "
            "Te quedan {{ grace_left }} día\\(s\\) antes de la suspensión\\.{% endif %}"
            "{% if offers %}\nEstos son los precios:{% for o in offers %}\n• "
            "{{ o.name|tg }}: *{{ o.amount_eur|tgmoney }}*{% endfor %}{% endif %}\nSi "
            "quieres continuar, escribe a tu responsable\\."
        ),
        ("manager_trial_removal", "email_subject"): (
            "Quitar del servidor: {{ user_name }}"
        ),
        ("manager_trial_removal", "email_html"): (
            "<p>Hola, {{ name|e }},</p>"
            '{{ notice("La suscripción de " ~ user_name ~ " caducó el " ~ (expiry_date|longdate) ~ " y no se ha renovado.", "warn") }}'
            '{{ facts("Usuario", user_name, "Plan", plan_name, "Caducó el", expiry_date|longdate) }}'
            "<p>Las bibliotecas ya están ocultas, pero el usuario sigue en el servidor de "
            "Plex. Si no renueva, un administrador puede quitarlo desde el inicio o con "
            "<strong>Quitar de Plex</strong> en su página.</p>"
            '{{ button(site_url, "Abrir " ~ brand) }}'
        ),
        ("manager_trial_removal", "telegram"): (
            "🧹 *{{ user_name|tg }}* — caducó el {{ expiry_date|tg }} y no se ha "
            "renovado\\. Sigue en el servidor de Plex: si no renueva, hay que quitarlo\\."
        ),
        ("manager_renewal_request", "email_subject"):
            "{{ user_name }} ha solicitado la renovación",
        ("manager_renewal_request", "email_html"): (
            "<p>Hola, {{ name|e }},</p>"
            "<p><strong>{{ user_name|e }}</strong> ha solicitado renovar su suscripción.</p>"
            '{{ facts("Plan", plan_name, "Periodos", periods, "Importe", amount_eur|money,'
            ' "Nota", note or "—", "Vencimiento actual", expiry_date|longdate) }}'
            "<p>Cuando hayas recibido el pago, márcalo como pagado: solo entonces se amplía "
            "el vencimiento.</p>"
            '{{ button(site_url ~ "/requests", "Abrir las solicitudes") }}'
        ),
        ("manager_renewal_request", "telegram"): (
            "🔔 *{{ user_name|tg }}* ha solicitado renovar {{ plan_name|tg }}"
            "{% if periods > 1 %} por {{ periods }} periodos{% endif %}: "
            "*{{ amount_eur|tgmoney }}*\\."
            "{% if note +%}\nNota: {{ note|tg }}{% endif +%}"
            "\nDespués del pago, márcalo como pagado\\."
        ),
        ("user_renewal_paid", "email_subject"):
            "Pago registrado: {{ plan_name }} activo hasta el {{ expiry_date|longdate }}",
        ("user_renewal_paid", "email_html"): (
            "<p>Hola, {{ name|e }},</p>"
            "<p>tu pago se ha registrado y tu suscripción está renovada. ¡Gracias!</p>"
            '{{ facts("Plan", plan_name, "Importe", amount_eur|money,'
            ' "Nuevo vencimiento", expiry_date|longdate) }}'
            '{{ button(site_url, "Abrir " ~ brand) }}'
        ),
        ("user_renewal_paid", "telegram"): (
            "✅ Pago registrado, {{ name|tg }}\\. *{{ plan_name|tg }}* está activo hasta el "
            "*{{ expiry_date|longdate|tg }}*\\."
        ),
        ("user_library_given", "email_subject"):
            "{{ libraries|join(', ') }}: acceso hasta el {{ expiry_date|longdate }}",
        ("user_library_given", "email_html"): (
            "<p>Hola, {{ name|e }},</p>"
            "<p>durante un tiempo tienes bibliotecas adicionales en "
            "Plex, además de las que ya ves. Que lo disfrutes.</p>"
            '{{ facts("Bibliotecas", libraries|join(", "), "Último día", expiry_date|longdate) }}'
            '{{ button(site_url, "Abrir " ~ brand) }}'
        ),
        ("user_library_given", "telegram"): (
            "🎁 {{ name|tg }}, tienes acceso a *{{ libraries|join(', ')|tg }}* hasta el "
            "*{{ expiry_date|longdate|tg }}* incluido\\. Que lo disfrutes\\."
        ),
        ("user_library_end", "email_subject"):
            "{{ libraries|join(', ') }}: acceso hasta el {{ expiry_date|longdate }}",
        ("user_library_end", "email_html"): (
            "<p>Hola, {{ name|e }},</p>"
            "<p>tu acceso temporal a estas bibliotecas está a punto de terminar. A partir "
            "del día siguiente ya no las verás en Plex; las demás siguen como están.</p>"
            '{{ facts("Bibliotecas", libraries|join(", "), "Último día", expiry_date|longdate) }}'
            '{{ button(site_url, "Abrir " ~ brand) }}'
        ),
        ("user_library_end", "telegram"): (
            "⏳ {{ name|tg }}, tu acceso temporal a *{{ libraries|join(', ')|tg }}* termina el "
            "*{{ expiry_date|longdate|tg }}*\\. Las demás bibliotecas siguen como están\\."
        ),
        ("welcome", "email_subject"): "Te damos la bienvenida a {{ plan_name }}",
        ("welcome", "email_html"): (
            "<p>Hola, {{ name|e }},</p>"
            "<p>tu acceso está activo. Que lo disfrutes.</p>"
            '{{ facts("Plan", plan_name, "Vencimiento", expiry_date|longdate) }}'
            '{{ button(public_url, "Pedir películas y series") }}'
            "{% if telegram_link %}<p>¿Quieres recibir los recordatorios también por "
            "Telegram?</p>"
            '{{ button(telegram_link, "Conectar el bot") }}{% endif %}'
        ),
        ("welcome", "telegram"): (
            "🎉 ¡Hola, {{ name|tg }}\\! Tu *{{ plan_name|tg }}* está activo "
            "\\(vencimiento: {{ expiry_date|tg }}\\)\\."
            "{% if public_url +%}\nPeticiones: {{ public_url|tg }}{% endif %}"
        ),
        ("invite", "email_subject"):
            "Invitación al servidor de Plex de {{ inviter_name }}",
        ("invite", "email_html"): (
            "<p>Hola, {{ name|e }},</p>"
            "<p><strong>{{ inviter_name|e }}</strong> te ha invitado a su "
            "servidor de Plex.</p>"
            '{{ facts("Bibliotecas", libraries|join(", ") if libraries else "todas",'
            ' "Plan", plan_name or "-",'
            ' "Invitación válida hasta el", expires_date|longdate if expires_date else "-") }}'
            '{{ notice("Usa siempre la dirección " ~ email ~ ": con otra dirección"'
            ' " no se reconocerá tu acceso.", "warn") }}'
            "<p><strong>Si ya tienes una cuenta de Plex</strong></p>"
            "<ol>"
            "<li>Abre el correo de Plex y acepta la invitación "
            "(o ve a <a href=\"https://app.plex.tv\">app.plex.tv</a>).</li>"
            "<li>Vuelve aquí e inicia sesión con tu cuenta de Plex.</li>"
            "</ol>"
            "<p><strong>Si todavía no tienes una cuenta de Plex</strong></p>"
            "<ol>"
            "<li>Crea una cuenta gratuita en <a href=\"https://www.plex.tv\">plex.tv</a> "
            "con la dirección {{ email|e }}.</li>"
            "<li>Abre el correo de Plex y acepta la invitación.</li>"
            "<li>Vuelve aquí e inicia sesión con tu cuenta de Plex.</li>"
            "</ol>"
            '{{ button(login_url, "Iniciar sesión con Plex") }}'
        ),
    },
    "pt": {
        ("user_expiry", "email_subject"):
            "A sua subscrição {{ plan_name }} expira dentro de {{ days }} dia(s)",
        ("user_expiry", "email_html"): (
            "<p>Olá {{ name|e }},</p>"
            "<p>a sua subscrição <strong>{{ plan_name|e }}</strong> expira "
            "dentro de {{ days }} dia(s).</p>"
            '{{ facts("Plano", plan_name, "Expira em", expiry_date|longdate,'
            ' "Dias restantes", days) }}'
            "<p>Para não ficar sem acesso, contacte o seu responsável e renove.</p>"
            '{{ button(site_url, "Ver a sua subscrição") }}'
        ),
        ("user_expiry", "telegram"): (
            "⏳ Olá {{ name|tg }}\\! O seu *{{ plan_name|tg }}* expira em "
            "{{ expiry_date|tg }} \\(faltam {{ days }} d\\)\\. "
            "Renove com o seu responsável\\."
        ),
        ("manager_collect", "email_subject"):
            "A cobrar: {{ user_name }} — {{ plan_name }} expira dentro de {{ days }} dia(s)",
        ("manager_collect", "email_html"): (
            "<p>Olá {{ name|e }},</p>"
            "<p>há um pagamento a cobrar a <strong>{{ user_name|e }}</strong>.</p>"
            '{{ facts("Utilizador", user_name, "Plano", plan_name,'
            ' "Expira em", expiry_date|longdate, "Valor", amount_eur|money) }}'
            '{{ button(site_url, "Abrir " ~ brand) }}'
        ),
        ("manager_collect", "telegram"): (
            "💶 *{{ user_name|tg }}* — {{ plan_name|tg }} expira em {{ expiry_date|tg }} "
            "\\(faltam {{ days }} d\\)\\. A cobrar: *{{ amount_eur|tgmoney }}*\\. "
            "Cobre e renove\\."
        ),
        ("user_overdue", "email_subject"): (
            "{% if days == 0 %}A sua subscrição {{ plan_name }} expira hoje"
            "{% elif suspended %}Acesso {{ plan_name }} suspenso"
            "{% else %}A sua subscrição {{ plan_name }} expirou{% endif %}"
        ),
        ("user_overdue", "email_html"): (
            "<p>Olá {{ name|e }},</p>"
            "{% if days == 0 %}"
            '{{ notice("A sua subscrição expira hoje.", "warn") }}'
            '{{ facts("Plano", plan_name, "Expira em", expiry_date|longdate) }}'
            "<p>Renove já com o seu responsável para não perder o acesso.</p>"
            "{% elif suspended %}"
            '{{ notice("O seu acesso está suspenso: a subscrição expirou.", "stop") }}'
            '{{ facts("Plano", plan_name, "Expirou em", expiry_date|longdate) }}'
            "<p>Renove com o seu responsável para o recuperar.</p>"
            "{% else %}"
            '{{ notice("Subscrição expirada. Ainda tem " ~ grace_left ~'
            ' " dia(s) antes da suspensão.", "warn") }}'
            '{{ facts("Plano", plan_name, "Expirou em", expiry_date|longdate) }}'
            "<p>Renove já com o seu responsável para não perder o acesso.</p>"
            "{% endif %}"
            '{{ button(site_url, "Ver a sua subscrição") }}'
        ),
        ("user_overdue", "telegram"): (
            "{% if days == 0 %}⏳ Olá {{ name|tg }}, o seu *{{ plan_name|tg }}* expira hoje\\. "
            "Renove agora\\."
            "{% elif suspended %}🚫 Olá {{ name|tg }}, o seu *{{ plan_name|tg }}* expirou e o "
            "acesso está suspenso\\. Renove para o recuperar\\."
            "{% else %}⚠️ Olá {{ name|tg }}, *{{ plan_name|tg }}* expirou em "
            "{{ expiry_date|tg }}\\. Tolerância: {{ grace_left }} d\\. "
            "Renove agora\\.{% endif %}"
        ),
        ("manager_overdue", "email_subject"):
            "A cobrar: {{ user_name }} — {{ plan_name }} expirado",
        ("manager_overdue", "email_html"): (
            "<p>Olá {{ name|e }},</p>"
            '{{ notice("Subscrição expirada: o acesso de " ~ user_name ~ '
            '" está prestes a ser suspenso.", "warn") }}'
            '{{ facts("Utilizador", user_name, "Plano", plan_name,'
            ' "Expirou em", expiry_date|longdate, "Valor", amount_eur|money) }}'
            '{{ button(site_url, "Abrir " ~ brand) }}'
        ),
        ("manager_overdue", "telegram"): (
            "💶 *{{ user_name|tg }}* — {{ plan_name|tg }} expirou em {{ expiry_date|tg }}\\. "
            "A cobrar: *{{ amount_eur|tgmoney }}*\\. Cobre e renove\\."
        ),
        ("manager_digest", "email_subject"):
            "A cobrar: {{ count }} subscrição(ões) dentro de {{ window_days }} dias",
        ("manager_digest", "email_html"): (
            "<p>Olá {{ name|e }},</p>"
            "<p>tem <strong>{{ count }}</strong> subscrição(ões) a cobrar nos próximos "
            "{{ window_days }} dias.</p>"
            "{{ rows(items[:40]) }}"
            "{% if count > 40 %}<p>…e mais {{ count - 40 }}. Abra o {{ brand }} para as ver "
            "todas.</p>{% endif %}"
            '{{ facts("Total a cobrar", total_eur|money) }}'
            '{{ button(site_url, "Abrir " ~ brand) }}'
        ),
        ("manager_digest", "telegram"): (
            "💶 Olá {{ name|tg }}, {{ count }} a cobrar dentro de {{ window_days }} dias:\n"
            "{% for it in items[:25] %}• {{ it.user_name|tg }} — {{ it.plan_name|tg }} · "
            "{{ it.expiry_date|tg }} · {{ it.amount_eur|tgmoney }}\n{% endfor %}"
            "{% if count > 25 %}\\+{{ count - 25 }} não mostradas\n{% endif %}"
            "Total: *{{ total_eur|tgmoney }}*"
        ),
        ("user_trial_expiry", "email_subject"): (
            "O seu período experimental termina dentro de {{ days }} dia(s)"
        ),
        ("user_trial_expiry", "email_html"): (
            "<p>Olá {{ name|e }},</p><p>o seu período experimental termina em <strong>"
            "{{ expiry_date|longdate }}</strong>.</p>{% if offers %}<p>Estes são os preços:"
            "{% for o in offers %}<br>• {{ o.name|e }}: <strong>{{ o.amount_eur|money }}"
            "</strong>{% endfor %}</p>{% endif %}<p>Se quiser continuar, escreva ao seu "
            'responsável.</p>{{ button(site_url, "Abrir " ~ brand) }}'
        ),
        ("user_trial_expiry", "telegram"): (
            "⏳ Olá {{ name|tg }}, o seu período experimental termina em "
            "{{ expiry_date|tg }}\\.{% if offers %}\nEstes são os preços:"
            "{% for o in offers %}\n• {{ o.name|tg }}: *{{ o.amount_eur|tgmoney }}*"
            "{% endfor %}{% endif %}\nSe quiser continuar, escreva ao seu responsável\\."
        ),
        ("user_trial_overdue", "email_subject"): (
            "{% if days == 0 %}O seu período experimental termina hoje{% else %}O seu "
            "período experimental terminou{% endif %}"
        ),
        ("user_trial_overdue", "email_html"): (
            "<p>Olá {{ name|e }},</p>{% if days == 0 %}<p>o seu período experimental "
            "termina hoje.</p>{% elif suspended %}"
            '{{ notice("O seu período experimental terminou e o acesso está suspenso.", "stop") }}'
            "{% else %}"
            '{{ notice("O seu período experimental terminou. Ainda tem " ~ grace_left ~ " dia(s) antes da suspensão.", "warn") }}'
            "{% endif %}{% if offers %}<p>Estes são os preços:{% for o in offers %}<br>• "
            "{{ o.name|e }}: <strong>{{ o.amount_eur|money }}</strong>{% endfor %}</p>"
            "{% endif %}<p>Se quiser continuar, escreva ao seu responsável.</p>"
            '{{ button(site_url, "Abrir " ~ brand) }}'
        ),
        ("user_trial_overdue", "telegram"): (
            "{% if days == 0 %}⏳ Olá {{ name|tg }}, o seu período experimental termina "
            "hoje\\.{% elif suspended %}🚫 Olá {{ name|tg }}, o seu período experimental "
            "terminou e o acesso está suspenso\\.{% else %}⚠️ Olá {{ name|tg }}, o seu "
            "período experimental terminou\\. Ainda tem {{ grace_left }} dia\\(s\\) antes "
            "da suspensão\\.{% endif %}{% if offers %}\nEstes são os preços:"
            "{% for o in offers %}\n• {{ o.name|tg }}: *{{ o.amount_eur|tgmoney }}*"
            "{% endfor %}{% endif %}\nSe quiser continuar, escreva ao seu responsável\\."
        ),
        ("manager_trial_removal", "email_subject"): (
            "Remover do servidor: {{ user_name }}"
        ),
        ("manager_trial_removal", "email_html"): (
            "<p>Olá {{ name|e }},</p>"
            '{{ notice("A subscrição de " ~ user_name ~ " expirou em " ~ (expiry_date|longdate) ~ " e não foi renovada.", "warn") }}'
            '{{ facts("Utilizador", user_name, "Plano", plan_name, "Expirou em", expiry_date|longdate) }}'
            "<p>As bibliotecas já estão ocultas, mas o utilizador continua no servidor "
            "Plex. Se não renovar, um administrador pode retirá-lo na página inicial ou "
            "com <strong>Remover do Plex</strong> na página dele.</p>"
            '{{ button(site_url, "Abrir " ~ brand) }}'
        ),
        ("manager_trial_removal", "telegram"): (
            "🧹 *{{ user_name|tg }}* — expirou em {{ expiry_date|tg }} e não foi "
            "renovado\\. Continua no servidor Plex: se não renovar, deve ser removido\\."
        ),
        ("manager_renewal_request", "email_subject"):
            "{{ user_name }} pediu a renovação",
        ("manager_renewal_request", "email_html"): (
            "<p>Olá {{ name|e }},</p>"
            "<p><strong>{{ user_name|e }}</strong> pediu para renovar a subscrição.</p>"
            '{{ facts("Plano", plan_name, "Períodos", periods, "Valor", amount_eur|money,'
            ' "Nota", note or "—", "Fim do prazo atual", expiry_date|longdate) }}'
            "<p>Quando receber o pagamento, marque-o como pago: só então o prazo é "
            "prolongado.</p>"
            '{{ button(site_url ~ "/requests", "Abrir os pedidos") }}'
        ),
        ("manager_renewal_request", "telegram"): (
            "🔔 *{{ user_name|tg }}* pediu a renovação de {{ plan_name|tg }}"
            "{% if periods > 1 %} por {{ periods }} períodos{% endif %}: "
            "*{{ amount_eur|tgmoney }}*\\."
            "{% if note +%}\nNota: {{ note|tg }}{% endif +%}"
            "\nDepois do pagamento, marque\\-o como pago\\."
        ),
        ("user_renewal_paid", "email_subject"):
            "Pagamento registado: {{ plan_name }} ativo até {{ expiry_date|longdate }}",
        ("user_renewal_paid", "email_html"): (
            "<p>Olá {{ name|e }},</p>"
            "<p>o seu pagamento foi registado e a subscrição está renovada. Obrigado!</p>"
            '{{ facts("Plano", plan_name, "Valor", amount_eur|money,'
            ' "Novo fim do prazo", expiry_date|longdate) }}'
            '{{ button(site_url, "Abrir " ~ brand) }}'
        ),
        ("user_renewal_paid", "telegram"): (
            "✅ Pagamento registado, {{ name|tg }}\\! *{{ plan_name|tg }}* está ativo até "
            "*{{ expiry_date|longdate|tg }}*\\."
        ),
        ("user_library_given", "email_subject"):
            "{{ libraries|join(', ') }}: acesso até {{ expiry_date|longdate }}",
        ("user_library_given", "email_html"): (
            "<p>Olá, {{ name|e }},</p>"
            "<p>durante algum tempo tem bibliotecas adicionais no "
            "Plex, para além das que já vê. Bom visionamento.</p>"
            '{{ facts("Bibliotecas", libraries|join(", "), "Último dia", expiry_date|longdate) }}'
            '{{ button(site_url, "Abrir " ~ brand) }}'
        ),
        ("user_library_given", "telegram"): (
            "🎁 {{ name|tg }}, tem acesso a *{{ libraries|join(', ')|tg }}* até "
            "*{{ expiry_date|longdate|tg }}* inclusive\\. Bom visionamento\\."
        ),
        ("user_library_end", "email_subject"):
            "{{ libraries|join(', ') }}: acesso até {{ expiry_date|longdate }}",
        ("user_library_end", "email_html"): (
            "<p>Olá, {{ name|e }},</p>"
            "<p>o seu acesso temporário a estas bibliotecas está prestes a terminar. A partir "
            "do dia seguinte deixará de as ver no Plex; as outras ficam como estão.</p>"
            '{{ facts("Bibliotecas", libraries|join(", "), "Último dia", expiry_date|longdate) }}'
            '{{ button(site_url, "Abrir " ~ brand) }}'
        ),
        ("user_library_end", "telegram"): (
            "⏳ {{ name|tg }}, o seu acesso temporário a *{{ libraries|join(', ')|tg }}* termina em "
            "*{{ expiry_date|longdate|tg }}*\\. As outras bibliotecas ficam como estão\\."
        ),
        ("welcome", "email_subject"): "Damos-lhe as boas-vindas ao {{ plan_name }}",
        ("welcome", "email_html"): (
            "<p>Olá {{ name|e }},</p>"
            "<p>o seu acesso está ativo. Bons filmes.</p>"
            '{{ facts("Plano", plan_name, "Fim do prazo", expiry_date|longdate) }}'
            '{{ button(public_url, "Pedir filmes e séries") }}'
            "{% if telegram_link %}<p>Quer receber os lembretes também no Telegram?</p>"
            '{{ button(telegram_link, "Ligar o bot") }}{% endif %}'
        ),
        ("welcome", "telegram"): (
            "🎉 Olá {{ name|tg }}\\! O seu *{{ plan_name|tg }}* está ativo "
            "\\(fim do prazo: {{ expiry_date|tg }}\\)\\."
            "{% if public_url +%}\nPedidos: {{ public_url|tg }}{% endif %}"
        ),
        ("invite", "email_subject"):
            "Convite para o servidor Plex de {{ inviter_name }}",
        ("invite", "email_html"): (
            "<p>Olá {{ name|e }},</p>"
            "<p><strong>{{ inviter_name|e }}</strong> convidou-o para o seu "
            "servidor Plex.</p>"
            '{{ facts("Bibliotecas", libraries|join(", ") if libraries else "todas",'
            ' "Plano", plan_name or "-",'
            ' "Convite válido até", expires_date|longdate if expires_date else "-") }}'
            '{{ notice("Use sempre o endereço " ~ email ~ ": com outro endereço"'
            ' " o acesso não será reconhecido.", "warn") }}'
            "<p><strong>Se já tem uma conta Plex</strong></p>"
            "<ol>"
            "<li>Abra o e-mail do Plex e aceite a partilha "
            "(ou vá a <a href=\"https://app.plex.tv\">app.plex.tv</a>).</li>"
            "<li>Volte aqui e inicie sessão com a sua conta Plex.</li>"
            "</ol>"
            "<p><strong>Se ainda não tem uma conta Plex</strong></p>"
            "<ol>"
            "<li>Crie uma conta gratuita em <a href=\"https://www.plex.tv\">plex.tv</a> "
            "com o endereço {{ email|e }}.</li>"
            "<li>Abra o e-mail do Plex e aceite a partilha.</li>"
            "<li>Volte aqui e inicie sessão com a sua conta Plex.</li>"
            "</ol>"
            '{{ button(login_url, "Iniciar sessão com o Plex") }}'
        ),
    },
}
