package com.heychatbot.mobile.security

import android.content.Context
import androidx.security.crypto.EncryptedSharedPreferences
import androidx.security.crypto.MasterKey

/**
 * Stores each mobile user's own Email/Calendar OAuth and backend WebSocket
 * credentials inside Android Keystore-backed EncryptedSharedPreferences.
 * The shared master GEMINI_API_KEY is never stored on mobile devices.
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

    fun getWsUrl(): String? = prefs.getString(KEY_WS_URL, null)
    fun getWsAuthToken(): String? = prefs.getString(KEY_WS_AUTH_TOKEN, null)
    fun getGoogleClientId(): String? = prefs.getString(KEY_GOOGLE_CLIENT_ID, null)
    fun getGoogleRefreshToken(): String? = prefs.getString(KEY_GOOGLE_REFRESH_TOKEN, null)

    fun isConfigured(): Boolean =
        !getWsUrl().isNullOrBlank() &&
            !getWsAuthToken().isNullOrBlank() &&
            !getGoogleClientId().isNullOrBlank() &&
            !getGoogleRefreshToken().isNullOrBlank()

    fun clear() {
        prefs.edit().clear().apply()
    }

    private companion object {
        const val KEY_WS_URL = "ws_url"
        const val KEY_WS_AUTH_TOKEN = "ws_auth_token"
        const val KEY_GOOGLE_CLIENT_ID = "google_client_id"
        const val KEY_GOOGLE_REFRESH_TOKEN = "google_refresh_token"
    }
}
