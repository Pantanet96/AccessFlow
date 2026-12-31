"""Built-in message texts in French, German, Spanish and Portuguese.

Same keys and variables as DEFAULTS in notification_templates, which merges
these in; Italian and English live there. Telegram texts are MarkdownV2.
"""

TEXTS: dict[str, dict[tuple[str, str], str]] = {
    "fr": {
        ("user_expiry", "email_subject"):
            "Votre abonnement {{ plan_name }} expire "
            "{% if days == 1 %}demain{% else %}dans {{ days }} jours{% endif %}",
        ("user_expiry", "email_html"): (
            "<p>Bonjour {{ name|e }},</p>"
            "<p>votre abonnement <strong>{{ plan_name|e }}</strong> expire "
            "{% if days == 1 %}demain{% else %}dans {{ days }} jours{% endif %}, "
            "le {{ expiry_date|longdate }}.</p>"
            '{{ facts("Formule", plan_name, "Expire le", expiry_date|longdate,'
            ' "Jours restants", days) }}'
            "<p>Si vous souhaitez continuer, écrivez à {{ contact_name|e }}.</p>"
            '{{ button(site_url, "Voir votre abonnement") }}'
        ),
        ("user_expiry", "telegram"): (
            "⏳ Bonjour {{ name|tg }}\\! Votre *{{ plan_name|tg }}* expire le "
            "{{ expiry_date|tg }} \\({% if days == 1 %}demain{% else %}dans {{ days }} jours{% endif %}\\)\\. "
            "Si vous souhaitez continuer, écrivez à {{ contact_name|tg }}\\."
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
            "<p>Pour garder votre accès, écrivez à {{ contact_name|e }}.</p>"
            "{% elif suspended %}"
            '{{ notice("Votre accès est suspendu : l\'abonnement a expiré.", "stop") }}'
            '{{ facts("Formule", plan_name, "Expiré le", expiry_date|longdate) }}'
            "<p>Pour le rétablir, écrivez à {{ contact_name|e }}.</p>"
            "{% else %}"
            '{{ notice("Abonnement expiré. Il vous reste " ~ grace_left ~'
            ' (" jour" if grace_left == 1 else " jours") ~ " avant la suspension.", "warn") }}'
            '{{ facts("Formule", plan_name, "Expiré le", expiry_date|longdate) }}'
            "<p>Pour garder votre accès, écrivez à {{ contact_name|e }}.</p>"
            "{% endif %}"
            '{{ button(site_url, "Voir votre abonnement") }}'
        ),
        ("user_overdue", "telegram"): (
            "{% if days == 0 %}⏳ Bonjour {{ name|tg }}, votre *{{ plan_name|tg }}* expire "
            "aujourd'hui\\. Pour garder votre accès, écrivez à {{ contact_name|tg }}\\."
            "{% elif suspended %}🚫 Bonjour {{ name|tg }}, votre *{{ plan_name|tg }}* a "
            "expiré et l'accès est suspendu\\. Pour le rétablir, "
            "écrivez à {{ contact_name|tg }}\\."
            "{% else %}⚠️ Bonjour {{ name|tg }}, *{{ plan_name|tg }}* a expiré le "
            "{{ expiry_date|tg }}\\. Il vous reste {{ grace_left }} "
            "{{ 'jour' if grace_left == 1 else 'jours' }} avant la suspension\\. "
            "Pour garder votre accès, écrivez à {{ contact_name|tg }}\\.{% endif %}"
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
            "Votre essai se termine {% if days == 1 %}demain{% else %}dans {{ days }} jours{% endif %}"
        ),
        ("user_trial_expiry", "email_html"): (
            "<p>Bonjour {{ name|e }},</p><p>votre essai se termine le <strong>"
            "{{ expiry_date|longdate }}</strong>.</p>{% if offers %}<p>Voici les prix :"
            "{% for o in offers %}<br>• {{ o.name|e }}: <strong>{{ o.amount_eur|money }}"
            "</strong>{% endfor %}</p>{% endif %}<p>Si vous souhaitez continuer, écrivez à "
            '{{ contact_name|e }}.</p>{{ button(site_url, "Ouvrir " ~ brand) }}'
        ),
        ("user_trial_expiry", "telegram"): (
            "⏳ Bonjour {{ name|tg }}, votre essai se termine le {{ expiry_date|tg }}\\."
            "{% if offers +%}\nVoici les prix :{% for o in offers +%}\n• {{ o.name|tg }}: *"
            "{{ o.amount_eur|tgmoney }}*{% endfor %}{% endif +%}\nSi vous souhaitez "
            "continuer, écrivez à {{ contact_name|tg }}\\."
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
            '{{ notice("Votre essai est terminé. Il vous reste " ~ grace_left ~ (" jour" if grace_left == 1 else " jours") ~ " avant la suspension.", "warn") }}'
            "{% endif %}{% if offers %}<p>Voici les prix :{% for o in offers %}<br>• "
            "{{ o.name|e }}: <strong>{{ o.amount_eur|money }}</strong>{% endfor %}</p>"
            "{% endif %}<p>Si vous souhaitez continuer, écrivez à {{ contact_name|e }}.</p>"
            '{{ button(site_url, "Ouvrir " ~ brand) }}'
        ),
        ("user_trial_overdue", "telegram"): (
            "{% if days == 0 %}⏳ Bonjour {{ name|tg }}, votre essai se termine "
            "aujourd'hui\\.{% elif suspended %}🚫 Bonjour {{ name|tg }}, votre essai est "
            "terminé et l'accès est suspendu\\.{% else %}⚠️ Bonjour {{ name|tg }}, votre "
            "essai est terminé\\. Il vous reste {{ grace_left }} jour{{ '' if grace_left == 1 else 's' }} avant la "
            "suspension\\.{% endif %}{% if offers +%}\nVoici les prix :{% for o in offers +%}"
            "\n• {{ o.name|tg }}: *{{ o.amount_eur|tgmoney }}*{% endfor %}{% endif +%}\nSi "
            "vous souhaitez continuer, écrivez à {{ contact_name|tg }}\\."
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
        ("user_time_low", "email_subject"): (
            "Formule {{ plan_name }} : il reste {{ left }}"
        ),
        ("user_time_low", "email_html"): (
            "<p>Bonjour {{ name|e }},</p>"
            '{{ notice("Il vous reste " ~ left ~ ".", "warn") }}'
            '{{ facts("Formule", plan_name, "À utiliser avant le", expiry_date|longdate if '
            'expiry_date else "") }}'
            "{% if offers %}<p>Voici les prix :{% for o in offers %}<br>• {{ o.name|e }}: "
            "<strong>{{ o.amount_eur|money }}</strong>{% endfor %}</p>{% endif %}"
            "<p>Si vous souhaitez continuer, écrivez à {{ contact_name|e }}.</p>"
            '{{ button(site_url, "Ouvrir " ~ brand) }}'
        ),
        ("user_time_low", "telegram"): (
            "⏳ Bonjour {{ name|tg }}, il vous reste *{{ left|tg }}*\\."
            "{% if offers +%}\nVoici les prix :{% for o in offers +%}\n• {{ o.name|tg }}: *{{ "
            "o.amount_eur|tgmoney }}*{% endfor %}{% endif +%}\n"
            "Si vous souhaitez continuer, écrivez à {{ contact_name|tg }}\\."
        ),
        ("user_time_over", "email_subject"): (
            "{% if credit %}Vous avez utilisé tout votre crédit sur {% else %}"
            "Vous avez utilisé toutes vos minutes de visionnage sur {% endif %}{{ server_name }}"
        ),
        ("user_time_over", "email_html"): (
            "<p>Bonjour {{ name|e }},</p>"
            '{{ notice(("Vous avez utilisé tout votre crédit sur " if credit else '
            '"Vous avez utilisé toutes vos minutes de visionnage sur ") ~ server_name ~ ".", "stop") }}'
            '{{ facts("Formule", plan_name) }}'
            "{% if offers %}<p>Voici les prix :{% for o in offers %}<br>• {{ o.name|e }}: "
            "<strong>{{ o.amount_eur|money }}</strong>{% endfor %}</p>{% endif %}"
            "<p>Si vous souhaitez continuer, écrivez à {{ contact_name|e }}.</p>"
            '{{ button(site_url, "Ouvrir " ~ brand) }}'
        ),
        ("user_time_over", "telegram"): (
            "🚫 Bonjour {{ name|tg }}, {% if credit %}vous avez utilisé tout votre crédit sur {% else %}"
            "vous avez utilisé toutes vos minutes de visionnage sur {% endif %}"
            "*{{ server_name|tg }}*\\."
            "{% if offers +%}\nVoici les prix :{% for o in offers +%}\n• {{ o.name|tg }}: *{{ "
            "o.amount_eur|tgmoney }}*{% endfor %}{% endif +%}\n"
            "Si vous souhaitez continuer, écrivez à {{ contact_name|tg }}\\."
        ),
        ("user_topup_paid", "email_subject"): (
            "Paiement enregistré : vous avez maintenant {{ left }}"
        ),
        ("user_topup_paid", "email_html"): (
            "<p>Bonjour {{ name|e }},</p>"
            "<p>votre paiement a été enregistré. Merci !</p>"
            '{{ facts("Formule", plan_name, "Montant", amount_eur|money, "Reste", left, "À '
            'utiliser avant le", expiry_date|longdate if expiry_date else "") }}'
            '{{ button(site_url, "Ouvrir " ~ brand) }}'
        ),
        ("user_topup_paid", "telegram"): (
            "✅ Paiement enregistré, {{ name|tg }}\\! Vous avez maintenant *{{ left|tg }}*{% if "
            "expiry_date %}, à utiliser jusqu'au {{ "
            "expiry_date|longdate|tg }}{% endif %}\\."
        ),
        ("user_gift", "email_subject"): "Un cadeau pour vous : {{ gift }}",
        ("user_gift", "email_html"): (
            "<p>Bonjour {{ name|e }},</p>"
            "<p>vous avez <strong>{{ gift|e }}</strong> de plus, gratuitement.</p>"
            "{% if reason %}<p>{{ reason|e }}</p>{% endif %}"
            '{{ facts("Formule", plan_name, "Nouvelle échéance", expiry_date|longdate if expiry_date else "", "Reste", left) }}'
            '{{ button(site_url, "Ouvrir " ~ brand) }}'
        ),
        ("user_gift", "telegram"): (
            "🎁 Bonjour {{ name|tg }}, vous avez *{{ gift|tg }}* de plus, gratuitement\\."
            "{% if reason +%}\n{{ reason|tg }}{% endif %}"
            "{% if expiry_date +%}\nNouvelle échéance : {{ expiry_date|longdate|tg }}\\.{% endif %}"
            "{% if left +%}\nIl vous reste {{ left|tg }}\\.{% endif %}"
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
        ("welcome", "email_subject"): "Votre accès à Plex est actif",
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
            "<li>Revenez ensuite à cet e-mail et appuyez sur « Se connecter avec Plex ».</li>"
            "</ol>"
            "<p><strong>Si vous n'avez pas encore de compte Plex</strong></p>"
            "<ol>"
            "<li>Créez un compte gratuit sur <a href=\"https://www.plex.tv\">plex.tv</a> "
            "avec l'adresse {{ email|e }}.</li>"
            "<li>Ouvrez l'e-mail de Plex et acceptez le partage.</li>"
            "<li>Revenez ensuite à cet e-mail et appuyez sur « Se connecter avec Plex ».</li>"
            "</ol>"
            '{{ button(login_url, "Se connecter avec Plex") }}'
        ),
    },
    "de": {
        ("user_expiry", "email_subject"):
            "Dein Abo {{ plan_name }} läuft "
            "{% if days == 1 %}morgen{% else %}in {{ days }} Tagen{% endif %} ab",
        ("user_expiry", "email_html"): (
            "<p>Hallo {{ name|e }},</p>"
            "<p>dein Abo <strong>{{ plan_name|e }}</strong> läuft "
            "{% if days == 1 %}morgen{% else %}in {{ days }} Tagen{% endif %} ab, "
            "am {{ expiry_date|longdate }}.</p>"
            '{{ facts("Tarif", plan_name, "Läuft ab am", expiry_date|longdate,'
            ' "Verbleibende Tage", days) }}'
            "<p>Wenn du weitermachen möchtest, schreib {{ contact_name|e }}.</p>"
            '{{ button(site_url, "Abo ansehen") }}'
        ),
        ("user_expiry", "telegram"): (
            "⏳ Hallo {{ name|tg }}\\! Dein *{{ plan_name|tg }}* läuft am "
            "{{ expiry_date|tg }} ab \\({% if days == 1 %}morgen{% else %}in {{ days }} Tagen{% endif %}\\)\\. "
            "Wenn du weitermachen möchtest, schreib {{ contact_name|tg }}\\."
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
            "<p>Um den Zugang zu behalten, schreib {{ contact_name|e }}.</p>"
            "{% elif suspended %}"
            '{{ notice("Dein Zugang ist gesperrt: Das Abo ist abgelaufen.", "stop") }}'
            '{{ facts("Tarif", plan_name, "Abgelaufen am", expiry_date|longdate) }}'
            "<p>Um ihn wieder freizuschalten, schreib {{ contact_name|e }}.</p>"
            "{% else %}"
            '{{ notice("Abo abgelaufen. Dir " ~ ("bleibt" if grace_left == 1 else "bleiben") ~ " noch " ~'
            ' grace_left ~ (" Tag" if grace_left == 1 else " Tage") ~ " bis zur Sperrung.", "warn") }}'
            '{{ facts("Tarif", plan_name, "Abgelaufen am", expiry_date|longdate) }}'
            "<p>Um den Zugang zu behalten, schreib {{ contact_name|e }}.</p>"
            "{% endif %}"
            '{{ button(site_url, "Abo ansehen") }}'
        ),
        ("user_overdue", "telegram"): (
            "{% if days == 0 %}⏳ Hallo {{ name|tg }}, dein *{{ plan_name|tg }}* läuft heute ab\\."
            " Um den Zugang zu behalten, schreib {{ contact_name|tg }}\\."
            "{% elif suspended %}🚫 Hallo {{ name|tg }}, dein *{{ plan_name|tg }}* ist "
            "abgelaufen und der Zugang ist gesperrt\\. Um ihn wieder "
            "freizuschalten, schreib {{ contact_name|tg }}\\."
            "{% else %}⚠️ Hallo {{ name|tg }}, *{{ plan_name|tg }}* ist am "
            "{{ expiry_date|tg }} abgelaufen\\. Dir "
            "{{ 'bleibt' if grace_left == 1 else 'bleiben' }} noch {{ grace_left }} "
            "{{ 'Tag' if grace_left == 1 else 'Tage' }} bis zur Sperrung\\. "
            "Um den Zugang zu behalten, schreib {{ contact_name|tg }}\\.{% endif %}"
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
            "Dein Testzugang endet {% if days == 1 %}morgen{% else %}in {{ days }} Tagen{% endif %}"
        ),
        ("user_trial_expiry", "email_html"): (
            "<p>Hallo {{ name|e }},</p><p>dein Testzugang endet am <strong>"
            "{{ expiry_date|longdate }}</strong>.</p>{% if offers %}<p>Das sind die Preise:"
            "{% for o in offers %}<br>• {{ o.name|e }}: <strong>{{ o.amount_eur|money }}"
            "</strong>{% endfor %}</p>{% endif %}<p>Wenn du weitermachen möchtest, schreib "
            '{{ contact_name|e }}.</p>{{ button(site_url, brand ~ " öffnen") }}'
        ),
        ("user_trial_expiry", "telegram"): (
            "⏳ Hallo {{ name|tg }}, dein Testzugang endet am {{ expiry_date|tg }}\\."
            "{% if offers +%}\nDas sind die Preise:{% for o in offers +%}\n• {{ o.name|tg }}"
            ": *{{ o.amount_eur|tgmoney }}*{% endfor %}{% endif +%}\nWenn du weitermachen "
            "möchtest, schreib {{ contact_name|tg }}\\."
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
            '{{ notice("Dein Testzugang ist abgelaufen. Dir " ~ ("bleibt" if grace_left == 1 else "bleiben") ~ " noch " ~ grace_left ~ (" Tag" if grace_left == 1 else " Tage") ~ " bis zur Sperrung.", "warn") }}'
            "{% endif %}{% if offers %}<p>Das sind die Preise:{% for o in offers %}<br>• "
            "{{ o.name|e }}: <strong>{{ o.amount_eur|money }}</strong>{% endfor %}</p>"
            "{% endif %}<p>Wenn du weitermachen möchtest, schreib "
            '{{ contact_name|e }}.</p>{{ button(site_url, brand ~ " öffnen") }}'
        ),
        ("user_trial_overdue", "telegram"): (
            "{% if days == 0 %}⏳ Hallo {{ name|tg }}, dein Testzugang endet heute\\."
            "{% elif suspended %}🚫 Hallo {{ name|tg }}, dein Testzugang ist abgelaufen und "
            "der Zugang ist gesperrt\\.{% else %}⚠️ Hallo {{ name|tg }}, dein Testzugang "
            "ist abgelaufen\\. Dir bleib{{ 't' if grace_left == 1 else 'en' }} noch "
            "{{ grace_left }} Tag{{ '' if grace_left == 1 else 'e' }} bis zur "
            "Sperrung\\.{% endif %}{% if offers +%}\nDas sind die Preise:"
            "{% for o in offers +%}\n• {{ o.name|tg }}: *{{ o.amount_eur|tgmoney }}*"
            "{% endfor %}{% endif +%}\nWenn du weitermachen möchtest, schreib "
            "{{ contact_name|tg }}\\."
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
        ("user_time_low", "email_subject"): (
            "Tarif {{ plan_name }}: noch {{ left }} übrig"
        ),
        ("user_time_low", "email_html"): (
            "<p>Hallo {{ name|e }},</p>"
            '{{ notice("Du hast noch " ~ left ~ " übrig.", "warn") }}'
            '{{ facts("Tarif", plan_name, "Nutzbar bis", expiry_date|longdate if expiry_date '
            'else "") }}'
            "{% if offers %}<p>Das sind die Preise:{% for o in offers %}<br>• {{ o.name|e }}: "
            "<strong>{{ o.amount_eur|money }}</strong>{% endfor %}</p>{% endif %}"
            "<p>Wenn du weitermachen möchtest, schreib {{ contact_name|e }}.</p>"
            '{{ button(site_url, brand ~ " öffnen") }}'
        ),
        ("user_time_low", "telegram"): (
            "⏳ Hallo {{ name|tg }}, du hast noch *{{ left|tg }}* übrig\\."
            "{% if offers +%}\nDas sind die Preise:{% for o in offers +%}\n• {{ o.name|tg }}: *{{ "
            "o.amount_eur|tgmoney }}*{% endfor %}{% endif +%}\n"
            "Wenn du weitermachen möchtest, schreib {{ contact_name|tg }}\\."
        ),
        ("user_time_over", "email_subject"): (
            "{% if credit %}Du hast dein ganzes Guthaben auf {% else %}"
            "Du hast alle deine Sehminuten auf {% endif %}{{ server_name }} verbraucht"
        ),
        ("user_time_over", "email_html"): (
            "<p>Hallo {{ name|e }},</p>"
            '{{ notice(("Du hast dein ganzes Guthaben auf " if credit else '
            '"Du hast alle deine Sehminuten auf ") ~ server_name ~ " verbraucht.", "stop") }}'
            '{{ facts("Tarif", plan_name) }}'
            "{% if offers %}<p>Das sind die Preise:{% for o in offers %}<br>• {{ o.name|e }}: "
            "<strong>{{ o.amount_eur|money }}</strong>{% endfor %}</p>{% endif %}"
            "<p>Wenn du weitermachen möchtest, schreib {{ contact_name|e }}.</p>"
            '{{ button(site_url, brand ~ " öffnen") }}'
        ),
        ("user_time_over", "telegram"): (
            "🚫 Hallo {{ name|tg }}, {% if credit %}du hast dein ganzes Guthaben auf {% else %}"
            "du hast alle deine Sehminuten auf {% endif %}"
            "*{{ server_name|tg }}* verbraucht\\."
            "{% if offers +%}\nDas sind die Preise:{% for o in offers +%}\n• {{ o.name|tg }}: *{{ "
            "o.amount_eur|tgmoney }}*{% endfor %}{% endif +%}\n"
            "Wenn du weitermachen möchtest, schreib {{ contact_name|tg }}\\."
        ),
        ("user_topup_paid", "email_subject"): (
            "Zahlung erfasst: Du hast jetzt {{ left }}"
        ),
        ("user_topup_paid", "email_html"): (
            "<p>Hallo {{ name|e }},</p>"
            "<p>deine Zahlung wurde erfasst. Danke!</p>"
            '{{ facts("Tarif", plan_name, "Betrag", amount_eur|money, "Übrig", left, "Nutzbar '
            'bis", expiry_date|longdate if expiry_date else "") }}'
            '{{ button(site_url, brand ~ " öffnen") }}'
        ),
        ("user_topup_paid", "telegram"): (
            "✅ Zahlung erfasst, {{ name|tg }}\\! Du hast jetzt *{{ left|tg }}*{% if expiry_date"
            " %}, nutzbar bis {{ expiry_date|longdate|tg }}{% endif %}\\."
        ),
        ("user_gift", "email_subject"): "Ein Geschenk für dich: {{ gift }}",
        ("user_gift", "email_html"): (
            "<p>Hallo {{ name|e }},</p>"
            "<p>du bekommst <strong>{{ gift|e }}</strong> zusätzlich, kostenlos.</p>"
            "{% if reason %}<p>{{ reason|e }}</p>{% endif %}"
            '{{ facts("Tarif", plan_name, "Neues Ablaufdatum", expiry_date|longdate if expiry_date else "", "Übrig", left) }}'
            '{{ button(site_url, brand ~ " öffnen") }}'
        ),
        ("user_gift", "telegram"): (
            "🎁 Hallo {{ name|tg }}, du bekommst *{{ gift|tg }}* zusätzlich, kostenlos\\."
            "{% if reason +%}\n{{ reason|tg }}{% endif %}"
            "{% if expiry_date +%}\nNeues Ablaufdatum: {{ expiry_date|longdate|tg }}\\.{% endif %}"
            "{% if left +%}\nÜbrig: {{ left|tg }}\\.{% endif %}"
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
        ("welcome", "email_subject"): "Dein Plex-Zugang ist aktiv",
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
            "<li>Komm dann zu dieser E-Mail zurück und klicke auf „Mit Plex anmelden“.</li>"
            "</ol>"
            "<p><strong>Wenn du noch kein Plex-Konto hast</strong></p>"
            "<ol>"
            "<li>Erstelle ein kostenloses Konto auf <a href=\"https://www.plex.tv\">plex.tv</a> "
            "mit der Adresse {{ email|e }}.</li>"
            "<li>Öffne die E-Mail von Plex und nimm die Freigabe an.</li>"
            "<li>Komm dann zu dieser E-Mail zurück und klicke auf „Mit Plex anmelden“.</li>"
            "</ol>"
            '{{ button(login_url, "Mit Plex anmelden") }}'
        ),
    },
    "es": {
        ("user_expiry", "email_subject"):
            "Tu suscripción {{ plan_name }} vence "
            "{% if days == 1 %}mañana{% else %}en {{ days }} días{% endif %}",
        ("user_expiry", "email_html"): (
            "<p>Hola, {{ name|e }},</p>"
            "<p>tu suscripción <strong>{{ plan_name|e }}</strong> vence "
            "{% if days == 1 %}mañana{% else %}en {{ days }} días{% endif %}, "
            "el {{ expiry_date|longdate }}.</p>"
            '{{ facts("Plan", plan_name, "Vence el", expiry_date|longdate,'
            ' "Días restantes", days) }}'
            "<p>Si quieres continuar, escribe a {{ contact_name|e }}.</p>"
            '{{ button(site_url, "Ver tu suscripción") }}'
        ),
        ("user_expiry", "telegram"): (
            "⏳ ¡Hola, {{ name|tg }}\\! Tu *{{ plan_name|tg }}* vence el "
            "{{ expiry_date|tg }} \\({% if days == 1 %}mañana{% else %}en {{ days }} días{% endif %}\\)\\. "
            "Si quieres continuar, escribe a {{ contact_name|tg }}\\."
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
            "<p>Para no perder el acceso, escribe a {{ contact_name|e }}.</p>"
            "{% elif suspended %}"
            '{{ notice("Tu acceso está suspendido: la suscripción ha caducado.", "stop") }}'
            '{{ facts("Plan", plan_name, "Caducó el", expiry_date|longdate) }}'
            "<p>Para recuperarlo, escribe a {{ contact_name|e }}.</p>"
            "{% else %}"
            '{{ notice("Suscripción caducada. Te " ~ ("queda" if grace_left == 1 else "quedan") ~ " " ~'
            ' grace_left ~ (" día" if grace_left == 1 else " días") ~ " antes de la suspensión.", "warn") }}'
            '{{ facts("Plan", plan_name, "Caducó el", expiry_date|longdate) }}'
            "<p>Para no perder el acceso, escribe a {{ contact_name|e }}.</p>"
            "{% endif %}"
            '{{ button(site_url, "Ver tu suscripción") }}'
        ),
        ("user_overdue", "telegram"): (
            "{% if days == 0 %}⏳ Hola, {{ name|tg }}: tu *{{ plan_name|tg }}* vence hoy\\. "
            "Para no perder el acceso, escribe a {{ contact_name|tg }}\\."
            "{% elif suspended %}🚫 Hola, {{ name|tg }}: tu *{{ plan_name|tg }}* ha caducado y "
            "el acceso está suspendido\\. Para recuperarlo, "
            "escribe a {{ contact_name|tg }}\\."
            "{% else %}⚠️ Hola, {{ name|tg }}: *{{ plan_name|tg }}* caducó el "
            "{{ expiry_date|tg }}\\. Te "
            "{{ 'queda' if grace_left == 1 else 'quedan' }} {{ grace_left }} "
            "{{ 'día' if grace_left == 1 else 'días' }} antes de la suspensión\\. "
            "Para no perder el acceso, escribe a {{ contact_name|tg }}\\.{% endif %}"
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
            "Tu prueba termina {% if days == 1 %}mañana{% else %}en {{ days }} días{% endif %}"
        ),
        ("user_trial_expiry", "email_html"): (
            "<p>Hola, {{ name|e }},</p><p>tu prueba termina el <strong>"
            "{{ expiry_date|longdate }}</strong>.</p>{% if offers %}<p>Estos son los "
            "precios:{% for o in offers %}<br>• {{ o.name|e }}: <strong>"
            "{{ o.amount_eur|money }}</strong>{% endfor %}</p>{% endif %}<p>Si quieres "
            "continuar, escribe a {{ contact_name|e }}.</p>"
            '{{ button(site_url, "Abrir " ~ brand) }}'
        ),
        ("user_trial_expiry", "telegram"): (
            "⏳ Hola, {{ name|tg }}, tu prueba termina el {{ expiry_date|tg }}\\."
            "{% if offers +%}\nEstos son los precios:{% for o in offers +%}\n• "
            "{{ o.name|tg }}: *{{ o.amount_eur|tgmoney }}*{% endfor %}{% endif +%}\nSi "
            "quieres continuar, escribe a {{ contact_name|tg }}\\."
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
            '{{ notice("Tu prueba ha terminado. Te " ~ ("queda" if grace_left == 1 else "quedan") ~ " " ~ grace_left ~ (" día" if grace_left == 1 else " días") ~ " antes de la suspensión.", "warn") }}'
            "{% endif %}{% if offers %}<p>Estos son los precios:{% for o in offers %}<br>• "
            "{{ o.name|e }}: <strong>{{ o.amount_eur|money }}</strong>{% endfor %}</p>"
            "{% endif %}<p>Si quieres continuar, escribe a {{ contact_name|e }}.</p>"
            '{{ button(site_url, "Abrir " ~ brand) }}'
        ),
        ("user_trial_overdue", "telegram"): (
            "{% if days == 0 %}⏳ Hola, {{ name|tg }}, tu prueba termina hoy\\."
            "{% elif suspended %}🚫 Hola, {{ name|tg }}, tu prueba ha terminado y el acceso "
            "está suspendido\\.{% else %}⚠️ Hola, {{ name|tg }}, tu prueba ha terminado\\. "
            "Te queda{{ '' if grace_left == 1 else 'n' }} {{ grace_left }} "
            "día{{ '' if grace_left == 1 else 's' }} antes de la suspensión\\.{% endif %}"
            "{% if offers +%}\nEstos son los precios:{% for o in offers +%}\n• "
            "{{ o.name|tg }}: *{{ o.amount_eur|tgmoney }}*{% endfor %}{% endif +%}\nSi "
            "quieres continuar, escribe a {{ contact_name|tg }}\\."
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
        ("user_time_low", "email_subject"): (
            "Plan {{ plan_name }}: quedan {{ left }}"
        ),
        ("user_time_low", "email_html"): (
            "<p>Hola, {{ name|e }},</p>"
            '{{ notice("Te quedan " ~ left ~ ".", "warn") }}'
            '{{ facts("Plan", plan_name, "Para usar hasta el", expiry_date|longdate if '
            'expiry_date else "") }}'
            "{% if offers %}<p>Estos son los precios:{% for o in offers %}<br>• {{ o.name|e }}: "
            "<strong>{{ o.amount_eur|money }}</strong>{% endfor %}</p>{% endif %}"
            "<p>Si quieres continuar, escribe a {{ contact_name|e }}.</p>"
            '{{ button(site_url, "Abrir " ~ brand) }}'
        ),
        ("user_time_low", "telegram"): (
            "⏳ Hola, {{ name|tg }}, te quedan *{{ left|tg }}*\\."
            "{% if offers +%}\nEstos son los precios:{% for o in offers +%}\n• {{ o.name|tg }}: "
            "*{{ o.amount_eur|tgmoney }}*{% endfor %}{% endif +%}\n"
            "Si quieres continuar, escribe a {{ contact_name|tg }}\\."
        ),
        ("user_time_over", "email_subject"): (
            "{% if credit %}Has consumido todo el crédito en {% else %}"
            "Has consumido todos los minutos de visualización en {% endif %}{{ server_name }}"
        ),
        ("user_time_over", "email_html"): (
            "<p>Hola, {{ name|e }},</p>"
            '{{ notice(("Has consumido todo el crédito en " if credit else '
            '"Has consumido todos los minutos de visualización en ") ~ server_name ~ ".", "stop") }}'
            '{{ facts("Plan", plan_name) }}'
            "{% if offers %}<p>Estos son los precios:{% for o in offers %}<br>• {{ o.name|e }}: "
            "<strong>{{ o.amount_eur|money }}</strong>{% endfor %}</p>{% endif %}"
            "<p>Si quieres continuar, escribe a {{ contact_name|e }}.</p>"
            '{{ button(site_url, "Abrir " ~ brand) }}'
        ),
        ("user_time_over", "telegram"): (
            "🚫 Hola, {{ name|tg }}, {% if credit %}has consumido todo el crédito en {% else %}"
            "has consumido todos los minutos de visualización en {% endif %}"
            "*{{ server_name|tg }}*\\."
            "{% if offers +%}\nEstos son los precios:{% for o in offers +%}\n• {{ o.name|tg }}: "
            "*{{ o.amount_eur|tgmoney }}*{% endfor %}{% endif +%}\n"
            "Si quieres continuar, escribe a {{ contact_name|tg }}\\."
        ),
        ("user_topup_paid", "email_subject"): (
            "Pago registrado: ahora tienes {{ left }}"
        ),
        ("user_topup_paid", "email_html"): (
            "<p>Hola, {{ name|e }},</p>"
            "<p>tu pago se ha registrado. ¡Gracias!</p>"
            '{{ facts("Plan", plan_name, "Importe", amount_eur|money, "Quedan", left, "Para usar '
            'hasta el", expiry_date|longdate if expiry_date else "") }}'
            '{{ button(site_url, "Abrir " ~ brand) }}'
        ),
        ("user_topup_paid", "telegram"): (
            "✅ Pago registrado, {{ name|tg }}\\. Ahora tienes *{{ left|tg }}*{% if expiry_date"
            " %}, para usar hasta el {{ expiry_date|longdate|tg }}{% endif "
            "%}\\."
        ),
        ("user_gift", "email_subject"): "Un regalo para ti: {{ gift }}",
        ("user_gift", "email_html"): (
            "<p>Hola, {{ name|e }},</p>"
            "<p>tienes <strong>{{ gift|e }}</strong> más, gratis.</p>"
            "{% if reason %}<p>{{ reason|e }}</p>{% endif %}"
            '{{ facts("Plan", plan_name, "Nuevo vencimiento", expiry_date|longdate if expiry_date else "", "Quedan", left) }}'
            '{{ button(site_url, "Abrir " ~ brand) }}'
        ),
        ("user_gift", "telegram"): (
            "🎁 Hola, {{ name|tg }}\\. Tienes *{{ gift|tg }}* más, gratis\\."
            "{% if reason +%}\n{{ reason|tg }}{% endif %}"
            "{% if expiry_date +%}\nNuevo vencimiento: {{ expiry_date|longdate|tg }}\\.{% endif %}"
            "{% if left +%}\nTe quedan {{ left|tg }}\\.{% endif %}"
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
        ("welcome", "email_subject"): "Tu acceso a Plex está activo",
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
            "<li>Luego vuelve a este correo y pulsa «Iniciar sesión con Plex».</li>"
            "</ol>"
            "<p><strong>Si todavía no tienes una cuenta de Plex</strong></p>"
            "<ol>"
            "<li>Crea una cuenta gratuita en <a href=\"https://www.plex.tv\">plex.tv</a> "
            "con la dirección {{ email|e }}.</li>"
            "<li>Abre el correo de Plex y acepta la invitación.</li>"
            "<li>Luego vuelve a este correo y pulsa «Iniciar sesión con Plex».</li>"
            "</ol>"
            '{{ button(login_url, "Iniciar sesión con Plex") }}'
        ),
    },
    "pt": {
        ("user_expiry", "email_subject"):
            "A sua subscrição {{ plan_name }} expira "
            "{% if days == 1 %}amanhã{% else %}dentro de {{ days }} dias{% endif %}",
        ("user_expiry", "email_html"): (
            "<p>Olá {{ name|e }},</p>"
            "<p>a sua subscrição <strong>{{ plan_name|e }}</strong> expira "
            "{% if days == 1 %}amanhã{% else %}dentro de {{ days }} dias{% endif %}, "
            "a {{ expiry_date|longdate }}.</p>"
            '{{ facts("Plano", plan_name, "Expira em", expiry_date|longdate,'
            ' "Dias restantes", days) }}'
            "<p>Se quiser continuar, escreva a {{ contact_name|e }}.</p>"
            '{{ button(site_url, "Ver a sua subscrição") }}'
        ),
        ("user_expiry", "telegram"): (
            "⏳ Olá {{ name|tg }}\\! O seu *{{ plan_name|tg }}* expira em "
            "{{ expiry_date|tg }} \\({% if days == 1 %}amanhã{% else %}dentro de {{ days }} dias{% endif %}\\)\\. "
            "Se quiser continuar, escreva a {{ contact_name|tg }}\\."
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
            "<p>Para não perder o acesso, escreva a {{ contact_name|e }}.</p>"
            "{% elif suspended %}"
            '{{ notice("O seu acesso está suspenso: a subscrição expirou.", "stop") }}'
            '{{ facts("Plano", plan_name, "Expirou em", expiry_date|longdate) }}'
            "<p>Para o recuperar, escreva a {{ contact_name|e }}.</p>"
            "{% else %}"
            '{{ notice("Subscrição expirada. Ainda tem " ~ grace_left ~'
            ' (" dia" if grace_left == 1 else " dias") ~ " antes da suspensão.", "warn") }}'
            '{{ facts("Plano", plan_name, "Expirou em", expiry_date|longdate) }}'
            "<p>Para não perder o acesso, escreva a {{ contact_name|e }}.</p>"
            "{% endif %}"
            '{{ button(site_url, "Ver a sua subscrição") }}'
        ),
        ("user_overdue", "telegram"): (
            "{% if days == 0 %}⏳ Olá {{ name|tg }}, o seu *{{ plan_name|tg }}* expira hoje\\. "
            "Para não perder o acesso, escreva a {{ contact_name|tg }}\\."
            "{% elif suspended %}🚫 Olá {{ name|tg }}, o seu *{{ plan_name|tg }}* expirou e o "
            "acesso está suspenso\\. Para o recuperar, "
            "escreva a {{ contact_name|tg }}\\."
            "{% else %}⚠️ Olá {{ name|tg }}, *{{ plan_name|tg }}* expirou em "
            "{{ expiry_date|tg }}\\. Ainda tem {{ grace_left }} "
            "{{ 'dia' if grace_left == 1 else 'dias' }} antes da suspensão\\. "
            "Para não perder o acesso, escreva a {{ contact_name|tg }}\\.{% endif %}"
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
            "O seu período experimental termina "
            "{% if days == 1 %}amanhã{% else %}dentro de {{ days }} dias{% endif %}"
        ),
        ("user_trial_expiry", "email_html"): (
            "<p>Olá {{ name|e }},</p><p>o seu período experimental termina em <strong>"
            "{{ expiry_date|longdate }}</strong>.</p>{% if offers %}<p>Estes são os preços:"
            "{% for o in offers %}<br>• {{ o.name|e }}: <strong>{{ o.amount_eur|money }}"
            "</strong>{% endfor %}</p>{% endif %}<p>Se quiser continuar, escreva a "
            '{{ contact_name|e }}.</p>{{ button(site_url, "Abrir " ~ brand) }}'
        ),
        ("user_trial_expiry", "telegram"): (
            "⏳ Olá {{ name|tg }}, o seu período experimental termina em "
            "{{ expiry_date|tg }}\\.{% if offers +%}\nEstes são os preços:"
            "{% for o in offers +%}\n• {{ o.name|tg }}: *{{ o.amount_eur|tgmoney }}*"
            "{% endfor %}{% endif +%}\nSe quiser continuar, escreva a {{ contact_name|tg }}\\."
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
            '{{ notice("O seu período experimental terminou. Ainda tem " ~ grace_left ~ (" dia" if grace_left == 1 else " dias") ~ " antes da suspensão.", "warn") }}'
            "{% endif %}{% if offers %}<p>Estes são os preços:{% for o in offers %}<br>• "
            "{{ o.name|e }}: <strong>{{ o.amount_eur|money }}</strong>{% endfor %}</p>"
            "{% endif %}<p>Se quiser continuar, escreva a {{ contact_name|e }}.</p>"
            '{{ button(site_url, "Abrir " ~ brand) }}'
        ),
        ("user_trial_overdue", "telegram"): (
            "{% if days == 0 %}⏳ Olá {{ name|tg }}, o seu período experimental termina "
            "hoje\\.{% elif suspended %}🚫 Olá {{ name|tg }}, o seu período experimental "
            "terminou e o acesso está suspenso\\.{% else %}⚠️ Olá {{ name|tg }}, o seu "
            "período experimental terminou\\. Ainda tem {{ grace_left }} "
            "dia{{ '' if grace_left == 1 else 's' }} antes "
            "da suspensão\\.{% endif %}{% if offers +%}\nEstes são os preços:"
            "{% for o in offers +%}\n• {{ o.name|tg }}: *{{ o.amount_eur|tgmoney }}*"
            "{% endfor %}{% endif +%}\nSe quiser continuar, escreva a {{ contact_name|tg }}\\."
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
        ("user_time_low", "email_subject"): (
            "Plano {{ plan_name }}: restam {{ left }}"
        ),
        ("user_time_low", "email_html"): (
            "<p>Olá {{ name|e }},</p>"
            '{{ notice("Restam-lhe " ~ left ~ ".", "warn") }}'
            '{{ facts("Plano", plan_name, "Para usar até", expiry_date|longdate if expiry_date '
            'else "") }}'
            "{% if offers %}<p>Estes são os preços:{% for o in offers %}<br>• {{ o.name|e }}: "
            "<strong>{{ o.amount_eur|money }}</strong>{% endfor %}</p>{% endif %}"
            "<p>Se quiser continuar, escreva a {{ contact_name|e }}.</p>"
            '{{ button(site_url, "Abrir " ~ brand) }}'
        ),
        ("user_time_low", "telegram"): (
            "⏳ Olá {{ name|tg }}, restam\\-lhe *{{ left|tg }}*\\."
            "{% if offers +%}\nEstes são os preços:{% for o in offers +%}\n• {{ o.name|tg }}: *{{ "
            "o.amount_eur|tgmoney }}*{% endfor %}{% endif +%}\n"
            "Se quiser continuar, escreva a {{ contact_name|tg }}\\."
        ),
        ("user_time_over", "email_subject"): (
            "{% if credit %}Utilizou todo o crédito em {% else %}"
            "Utilizou todos os minutos de visualização em {% endif %}{{ server_name }}"
        ),
        ("user_time_over", "email_html"): (
            "<p>Olá {{ name|e }},</p>"
            '{{ notice(("Utilizou todo o crédito em " if credit else '
            '"Utilizou todos os minutos de visualização em ") ~ server_name ~ ".", "stop") }}'
            '{{ facts("Plano", plan_name) }}'
            "{% if offers %}<p>Estes são os preços:{% for o in offers %}<br>• {{ o.name|e }}: "
            "<strong>{{ o.amount_eur|money }}</strong>{% endfor %}</p>{% endif %}"
            "<p>Se quiser continuar, escreva a {{ contact_name|e }}.</p>"
            '{{ button(site_url, "Abrir " ~ brand) }}'
        ),
        ("user_time_over", "telegram"): (
            "🚫 Olá {{ name|tg }}, {% if credit %}utilizou todo o crédito em {% else %}"
            "utilizou todos os minutos de visualização em {% endif %}"
            "*{{ server_name|tg }}*\\."
            "{% if offers +%}\nEstes são os preços:{% for o in offers +%}\n• {{ o.name|tg }}: *{{ "
            "o.amount_eur|tgmoney }}*{% endfor %}{% endif +%}\n"
            "Se quiser continuar, escreva a {{ contact_name|tg }}\\."
        ),
        ("user_topup_paid", "email_subject"): (
            "Pagamento registado: tem agora {{ left }}"
        ),
        ("user_topup_paid", "email_html"): (
            "<p>Olá {{ name|e }},</p>"
            "<p>o seu pagamento foi registado. Obrigado!</p>"
            '{{ facts("Plano", plan_name, "Montante", amount_eur|money, "Restam", left, "Para '
            'usar até", expiry_date|longdate if expiry_date else "") }}'
            '{{ button(site_url, "Abrir " ~ brand) }}'
        ),
        ("user_topup_paid", "telegram"): (
            "✅ Pagamento registado, {{ name|tg }}\\! Tem agora *{{ left|tg }}*{% if expiry_date"
            " %}, para usar até {{ expiry_date|longdate|tg }}{% endif %}\\."
        ),
        ("user_gift", "email_subject"): "Um presente para si: {{ gift }}",
        ("user_gift", "email_html"): (
            "<p>Olá {{ name|e }},</p>"
            "<p>tem mais <strong>{{ gift|e }}</strong>, grátis.</p>"
            "{% if reason %}<p>{{ reason|e }}</p>{% endif %}"
            '{{ facts("Plano", plan_name, "Nova validade", expiry_date|longdate if expiry_date else "", "Restam", left) }}'
            '{{ button(site_url, "Abrir " ~ brand) }}'
        ),
        ("user_gift", "telegram"): (
            "🎁 Olá {{ name|tg }}, tem mais *{{ gift|tg }}*, grátis\\."
            "{% if reason +%}\n{{ reason|tg }}{% endif %}"
            "{% if expiry_date +%}\nNova validade: {{ expiry_date|longdate|tg }}\\.{% endif %}"
            "{% if left +%}\nRestam\\-lhe {{ left|tg }}\\.{% endif %}"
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
        ("welcome", "email_subject"): "O seu acesso ao Plex está ativo",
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
            "<li>Depois volte a este e-mail e prima «Iniciar sessão com o Plex».</li>"
            "</ol>"
            "<p><strong>Se ainda não tem uma conta Plex</strong></p>"
            "<ol>"
            "<li>Crie uma conta gratuita em <a href=\"https://www.plex.tv\">plex.tv</a> "
            "com o endereço {{ email|e }}.</li>"
            "<li>Abra o e-mail do Plex e aceite a partilha.</li>"
            "<li>Depois volte a este e-mail e prima «Iniciar sessão com o Plex».</li>"
            "</ol>"
            '{{ button(login_url, "Iniciar sessão com o Plex") }}'
        ),
    },
}
