"""Messaging platforms this build no longer ships, kept by name so leftovers in an existing home stay inert.

A home set up before the removal can still carry their ``platform_toolsets`` rows (the installers seeded
``whatsapp``, ``signal`` and ``qqbot``) and their credentials in ``.env``. The rows resolve as known
platform bundles instead of logging an invalid-toolset error, and the credentials stay in the child-process
blocklist so a terminal or code-execution child never receives them.
"""

RETIRED_PLATFORMS = frozenset({
    "bluebubbles", "buzz", "dingtalk", "email", "feishu", "google_chat", "irc", "line", "matrix",
    "mattermost", "ntfy", "photon", "qqbot", "raft", "signal", "simplex", "sms", "teams", "wecom",
    "wecom_callback", "weixin", "whatsapp", "whatsapp_cloud",
})

RETIRED_PLATFORM_SECRET_ENV = frozenset({
    "BLUEBUBBLES_PASSWORD", "BUZZ_AUTH_TAG", "BUZZ_PRIVATE_KEY", "BUZZ_RELAY_URL", "DINGTALK_CLIENT_SECRET",
    "EMAIL_PASSWORD", "FEISHU_APP_SECRET", "GOOGLE_CHAT_SERVICE_ACCOUNT_JSON", "IRC_NICKSERV_PASSWORD",
    "IRC_SERVER_PASSWORD", "LINE_CHANNEL_ACCESS_TOKEN", "LINE_CHANNEL_SECRET", "MATRIX_ACCESS_TOKEN",
    "MATRIX_PASSWORD", "MATRIX_RECOVERY_KEY", "MATTERMOST_TOKEN", "NTFY_TOKEN", "PHOTON_PROJECT_SECRET",
    "PHOTON_SIDECAR_TOKEN", "QQ_CLIENT_SECRET", "TEAMS_CLIENT_SECRET", "TEAMS_GRAPH_ACCESS_TOKEN",
    "TEAMS_INCOMING_WEBHOOK_URL", "TWILIO_AUTH_TOKEN", "WECOM_CALLBACK_CORP_SECRET",
    "WECOM_CALLBACK_ENCODING_AES_KEY", "WECOM_CALLBACK_TOKEN", "WECOM_SECRET", "WEIXIN_TOKEN",
    "WHATSAPP_CLOUD_ACCESS_TOKEN", "WHATSAPP_CLOUD_APP_SECRET", "WHATSAPP_CLOUD_VERIFY_TOKEN",
})
