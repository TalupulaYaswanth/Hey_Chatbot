package com.heychatbot.mobile.security

import android.content.Context
import androidx.security.crypto.EncryptedSharedPreferences
import androidx.security.crypto.MasterKey

data class UserAlarmPreferences(
    val calendarAllowed: Boolean = true,
    val emailAllowed: Boolean = true,
    val alarmsAllowed: Boolean = true,
    val floatingOrbAllowed: Boolean = true,
    val alarmLeadMinutes: Int = 1,
    val autoOpenMeetingLink: Boolean = true,
    val activeProfile: String = "Internship & Placement",
    val accentColorHex: String = "#10B981",
    val mailCalendarMode: String = "permissions",
    val customWakePhrase: String = SecureVault.DEFAULT_WAKE_PHRASE,
    val customWakeReply: String = SecureVault.DEFAULT_WAKE_REPLY,
    val autoWakeListen: Boolean = true,
)

/**
 * Stores each mobile user's own Email/Calendar OAuth, backend WebSocket
 * credentials, and alarm/profile preferences inside Android Keystore-backed
 * EncryptedSharedPreferences. Master GEMINI_API_KEY is never stored on device.
 */
class SecureVault(context: Context) {

    private val masterKey = MasterKey.Builder(context.applicationContext)
        .setKeyScheme(MasterKey.KeyScheme.AES256_GCM)
        .build()

    private val prefs = EncryptedSharedPreferences.create(
        context.applicationContext,
        "heychatbot_secure_vault",
        masterKey,
        EncryptedSharedPreferences.PrefKeyEncryptionScheme.AES256_SIV,
        EncryptedSharedPreferences.PrefValueEncryptionScheme.AES256_GCM,
    )

    fun saveUserConfig(
        wsUrl: String,
        wsAuthToken: String,
        googleClientId: String,
        googleRefreshToken: String,
    ) {
        prefs.edit()
            .putString(KEY_WS_URL, wsUrl.trim())
            .putString(KEY_WS_AUTH_TOKEN, wsAuthToken.trim())
            .putString(KEY_GOOGLE_CLIENT_ID, googleClientId.trim())
            .putString(KEY_GOOGLE_REFRESH_TOKEN, googleRefreshToken.trim())
            .apply()
    }

    fun savePreferences(preferences: UserAlarmPreferences) {
        prefs.edit()
            .putBoolean(KEY_CALENDAR_ALLOWED, preferences.calendarAllowed)
            .putBoolean(KEY_EMAIL_ALLOWED, preferences.emailAllowed)
            .putBoolean(KEY_ALARMS_ALLOWED, preferences.alarmsAllowed)
            .putBoolean(KEY_FLOATING_ORB_ALLOWED, preferences.floatingOrbAllowed)
            .putInt(KEY_ALARM_LEAD_MINUTES, preferences.alarmLeadMinutes.coerceIn(1, 30))
            .putBoolean(KEY_AUTO_OPEN_MEETING, preferences.autoOpenMeetingLink)
            .putString(KEY_ACTIVE_PROFILE, preferences.activeProfile)
            .putString(KEY_ACCENT_COLOR_HEX, preferences.accentColorHex)
            .putString(KEY_MAIL_CALENDAR_MODE, preferences.mailCalendarMode)
            .putString(KEY_WAKE_PHRASE, preferences.customWakePhrase.trim().ifBlank { DEFAULT_WAKE_PHRASE })
            .putString(KEY_WAKE_REPLY, preferences.customWakeReply.trim().ifBlank { DEFAULT_WAKE_REPLY })
            .putBoolean(KEY_AUTO_WAKE_LISTEN, preferences.autoWakeListen)
            .apply()
    }

    fun getPreferences(): UserAlarmPreferences = UserAlarmPreferences(
        calendarAllowed = prefs.getBoolean(KEY_CALENDAR_ALLOWED, true),
        emailAllowed = prefs.getBoolean(KEY_EMAIL_ALLOWED, true),
        alarmsAllowed = prefs.getBoolean(KEY_ALARMS_ALLOWED, true),
        floatingOrbAllowed = prefs.getBoolean(KEY_FLOATING_ORB_ALLOWED, true),
        alarmLeadMinutes = prefs.getInt(KEY_ALARM_LEAD_MINUTES, 1),
        autoOpenMeetingLink = prefs.getBoolean(KEY_AUTO_OPEN_MEETING, true),
        activeProfile = prefs.getString(KEY_ACTIVE_PROFILE, "Internship & Placement")
            ?: "Internship & Placement",
        accentColorHex = prefs.getString(KEY_ACCENT_COLOR_HEX, "#10B981") ?: "#10B981",
        mailCalendarMode = prefs.getString(KEY_MAIL_CALENDAR_MODE, "permissions") ?: "permissions",
        customWakePhrase = prefs.getString(KEY_WAKE_PHRASE, DEFAULT_WAKE_PHRASE)
            ?.takeIf { it.isNotBlank() } ?: DEFAULT_WAKE_PHRASE,
        customWakeReply = prefs.getString(KEY_WAKE_REPLY, DEFAULT_WAKE_REPLY)
            ?.takeIf { it.isNotBlank() } ?: DEFAULT_WAKE_REPLY,
        autoWakeListen = prefs.getBoolean(KEY_AUTO_WAKE_LISTEN, true),
    )

    fun savePersonalMailCalendarApiKey(apiKey: String) {
        prefs.edit().putString(KEY_PERSONAL_API_KEY, apiKey.trim()).apply()
    }

    fun getPersonalMailCalendarApiKey(): String? = prefs.getString(KEY_PERSONAL_API_KEY, null)

    fun saveAvatarPath(userId: String, path: String) {
        prefs.edit().putString("avatar_path_$userId", path).apply()
    }

    fun getAvatarPath(userId: String): String? = prefs.getString("avatar_path_$userId", null)

    fun saveHttpApiUrl(httpUrl: String) {
        prefs.edit().putString(KEY_HTTP_API_URL, httpUrl.trim().trimEnd('/')).apply()
    }

    fun getHttpApiUrl(): String =
        prefs.getString(KEY_HTTP_API_URL, null)?.takeIf { it.isNotBlank() } ?: DEFAULT_HTTP_API_URL

    fun saveSession(userId: String, email: String, displayName: String, sessionToken: String, authProvider: String) {
        prefs.edit()
            .putString(KEY_SESSION_USER_ID, userId)
            .putString(KEY_SESSION_EMAIL, email)
            .putString(KEY_SESSION_DISPLAY_NAME, displayName)
            .putString(KEY_SESSION_TOKEN, sessionToken)
            .putString(KEY_SESSION_PROVIDER, authProvider)
            .putString(KEY_WS_AUTH_TOKEN, sessionToken)
            .apply()
    }

    fun getSessionUserId(): String? = prefs.getString(KEY_SESSION_USER_ID, null)
    fun getSessionEmail(): String? = prefs.getString(KEY_SESSION_EMAIL, null)
    fun getSessionDisplayName(): String? = prefs.getString(KEY_SESSION_DISPLAY_NAME, null)
    fun getSessionToken(): String? = prefs.getString(KEY_SESSION_TOKEN, null)
    fun getSessionProvider(): String? = prefs.getString(KEY_SESSION_PROVIDER, null)

    fun isLoggedIn(): Boolean = !getSessionUserId().isNullOrBlank() && !getSessionToken().isNullOrBlank()

    fun logoutSession() {
        prefs.edit()
            .remove(KEY_SESSION_USER_ID)
            .remove(KEY_SESSION_EMAIL)
            .remove(KEY_SESSION_DISPLAY_NAME)
            .remove(KEY_SESSION_TOKEN)
            .remove(KEY_SESSION_PROVIDER)
            .remove(KEY_WS_AUTH_TOKEN)
            .apply()
    }

    fun saveAccountsJson(json: String) {
        prefs.edit().putString(KEY_LOCAL_ACCOUNTS_JSON, json).apply()
    }

    fun getAccountsJson(): String? = prefs.getString(KEY_LOCAL_ACCOUNTS_JSON, null)

    fun saveScheduledMeetingsJson(json: String) {
        prefs.edit().putString(KEY_SCHEDULED_MEETINGS_JSON, json).apply()
    }

    fun getScheduledMeetingsJson(): String? = prefs.getString(KEY_SCHEDULED_MEETINGS_JSON, null)

    fun getWsUrl(): String =
        prefs.getString(KEY_WS_URL, null)?.takeIf { it.isNotBlank() } ?: DEFAULT_WS_URL
    fun getWsAuthToken(): String? = prefs.getString(KEY_WS_AUTH_TOKEN, null)
    fun getGoogleClientId(): String? = prefs.getString(KEY_GOOGLE_CLIENT_ID, null)
    fun getGoogleRefreshToken(): String? = prefs.getString(KEY_GOOGLE_REFRESH_TOKEN, null)

    fun isConfigured(): Boolean = !getWsUrl().isNullOrBlank() && !getWsAuthToken().isNullOrBlank()

    fun hasPromptedLaunchPermissions(): Boolean = prefs.getBoolean(KEY_LAUNCH_PERMISSIONS_PROMPTED, false)

    fun markLaunchPermissionsPrompted() {
        prefs.edit().putBoolean(KEY_LAUNCH_PERMISSIONS_PROMPTED, true).apply()
    }

    fun clear() {
        prefs.edit().clear().apply()
    }

    companion object {
        const val DEFAULT_WAKE_PHRASE = "Hey Chatbot"
        const val DEFAULT_WAKE_REPLY =
            "Hey! I am Hey Chatbot, right here and listening. Ask me anything or say guide me."
        private const val KEY_WAKE_PHRASE = "custom_wake_phrase"
        private const val KEY_WAKE_REPLY = "custom_wake_reply"
        private const val KEY_AUTO_WAKE_LISTEN = "auto_wake_listen"
        private const val KEY_LAUNCH_PERMISSIONS_PROMPTED = "launch_permissions_prompted"
        const val DEFAULT_HTTP_API_URL = "https://hey-chatbot-backend.onrender.com"
        const val DEFAULT_WS_URL = "wss://hey-chatbot-backend.onrender.com/ws"
        const val KEY_WS_URL = "ws_url"
        const val KEY_WS_AUTH_TOKEN = "ws_auth_token"
        const val KEY_GOOGLE_CLIENT_ID = "google_client_id"
        const val KEY_GOOGLE_OAUTH_UNUSED = "unused"
        const val KEY_GOOGLE_REFRESH_TOKEN = "google_refresh_token"
        const val KEY_CALENDAR_ALLOWED = "calendar_allowed"
        const val KEY_EMAIL_ALLOWED = "email_allowed"
        const val KEY_ALARMS_ALLOWED = "alarms_allowed"
        const val KEY_FLOATING_ORB_ALLOWED = "floating_orb_allowed"
        const val KEY_ALARM_LEAD_MINUTES = "alarm_lead_minutes"
        const val KEY_AUTO_OPEN_MEETING = "auto_open_meeting"
        const val KEY_ACTIVE_PROFILE = "active_profile"
        const val KEY_SCHEDULED_MEETINGS_JSON = "scheduled_meetings_json"
        const val KEY_HTTP_API_URL = "http_api_url"
        const val KEY_SESSION_USER_ID = "session_user_id"
        const val KEY_SESSION_EMAIL = "session_email"
        const val KEY_SESSION_DISPLAY_NAME = "session_display_name"
        const val KEY_SESSION_TOKEN = "session_token"
        const val KEY_SESSION_PROVIDER = "session_provider"
        const val KEY_LOCAL_ACCOUNTS_JSON = "local_accounts_json"
        const val KEY_ACCENT_COLOR_HEX = "accent_color_hex"
        const val KEY_MAIL_CALENDAR_MODE = "mail_calendar_mode"
        const val KEY_PERSONAL_API_KEY = "personal_mail_calendar_api_key"
    }
}
