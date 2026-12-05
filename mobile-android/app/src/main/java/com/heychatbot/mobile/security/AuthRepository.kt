package com.heychatbot.mobile.security

import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONArray
import org.json.JSONObject
import java.net.URLEncoder
import java.security.MessageDigest
import java.security.SecureRandom
import java.util.Base64
import java.util.concurrent.TimeUnit
import javax.crypto.SecretKeyFactory
import javax.crypto.spec.PBEKeySpec

data class MobileUserSession(
    val userId: String,
    val email: String,
    val displayName: String,
    val authProvider: String,
    val sessionToken: String,
)

/**
 * Handles Signup, Login, Continue with Google, Reset Password, Profile Updates,
 * and Logout. Uses AWS `/auth/` HTTP API endpoints when configured, and encrypted local
 * PBKDF2-SHA256 storage inside SecureVault (EncryptedSharedPreferences).
 */
class AuthRepository(private val vault: SecureVault) {

    private val httpClient = OkHttpClient.Builder()
        .connectTimeout(10, TimeUnit.SECONDS)
        .readTimeout(15, TimeUnit.SECONDS)
        .build()

    fun currentSession(): MobileUserSession? {
        val uid = vault.getSessionUserId() ?: return null
        val token = vault.getSessionToken() ?: return null
        val base = vault.getHttpApiUrl()
        if (base.startsWith("https://") && token.startsWith("local.")) {
            return null
        }
        return MobileUserSession(
            userId = uid,
            email = vault.getSessionEmail().orEmpty(),
            displayName = vault.getSessionDisplayName() ?: uid,
            authProvider = vault.getSessionProvider() ?: "password",
            sessionToken = token,
        )
    }

    fun signup(userId: String, email: String, password: String): Result<MobileUserSession> = runCatching {
        val cleanUid = userId.trim()
        val cleanEmail = email.trim().lowercase()
        require(USER_ID_REGEX.matches(cleanUid)) { "User ID must be 3-32 chars (letters, digits, _ . -)" }
        require(EMAIL_REGEX.matches(cleanEmail)) { "Enter a valid email address" }
        require(password.length >= 8) { "Password must be at least 8 characters" }

        val base = vault.getHttpApiUrl()?.takeIf { it.startsWith("https://") }
        if (base != null) {
            val res = postJson(
                "$base/auth/signup",
                JSONObject()
                    .put("userId", cleanUid)
                    .put("email", cleanEmail)
                    .put("password", password)
                    .put("displayName", cleanUid)
            )
            val profile = res.getJSONObject("profile")
            val token = res.getString("sessionToken")
            val session = MobileUserSession(
                userId = profile.getString("userId"),
                email = profile.getString("email"),
                displayName = profile.getString("displayName"),
                authProvider = profile.optString("authProvider", "password"),
                sessionToken = token,
            )
            vault.saveSession(session.userId, session.email, session.displayName, session.sessionToken, session.authProvider)
            return@runCatching session
        }

        val accounts = loadLocalAccounts()
        for (i in 0 until accounts.length()) {
            val item = accounts.getJSONObject(i)
            if (item.optString("userId") == cleanUid || item.optString("email") == cleanEmail) {
                error("User ID or email is already registered")
            }
        }
        accounts.put(
            JSONObject()
                .put("userId", cleanUid)
                .put("email", cleanEmail)
                .put("displayName", cleanUid)
                .put("passwordHash", hashPassword(password))
                .put("authProvider", "password")
        )
        vault.saveAccountsJson(accounts.toString())
        val token = "local.${randomToken()}"
        val session = MobileUserSession(cleanUid, cleanEmail, cleanUid, "password", token)
        vault.saveSession(cleanUid, cleanEmail, cleanUid, token, "password")
        session
    }

    fun login(identifier: String, password: String): Result<MobileUserSession> = runCatching {
        val ident = identifier.trim()
        require(ident.isNotEmpty() && password.isNotEmpty()) { "Email/User ID and password are required" }

        val base = vault.getHttpApiUrl()?.takeIf { it.startsWith("https://") }
        if (base != null) {
            val res = postJson(
                "$base/auth/login",
                JSONObject().put("identifier", ident).put("password", password)
            )
            val profile = res.getJSONObject("profile")
            val token = res.getString("sessionToken")
            val session = MobileUserSession(
                userId = profile.getString("userId"),
                email = profile.getString("email"),
                displayName = profile.getString("displayName"),
                authProvider = profile.optString("authProvider", "password"),
                sessionToken = token,
            )
            vault.saveSession(session.userId, session.email, session.displayName, session.sessionToken, session.authProvider)
            return@runCatching session
        }

        val accounts = loadLocalAccounts()
        for (i in 0 until accounts.length()) {
            val item = accounts.getJSONObject(i)
            if (item.optString("userId") == ident || item.optString("email") == ident.lowercase()) {
                val stored = item.optString("passwordHash")
                if (stored.isNotBlank() && verifyPassword(password, stored)) {
                    val uid = item.getString("userId")
                    val email = item.getString("email")
                    val name = item.optString("displayName", uid)
                    val token = "local.${randomToken()}"
                    vault.saveSession(uid, email, name, token, "password")
                    return@runCatching MobileUserSession(uid, email, name, "password", token)
                }
            }
        }
        error("Invalid email/user ID or password")
    }

    fun buildGoogleOAuthStartUrl(): Result<String> = runCatching {
        val base = vault.getHttpApiUrl().takeIf { it.startsWith("https://") }
            ?: error("Render server URL is not configured")
        val cfg = getJson("$base/auth/google/config")
        if (!cfg.optBoolean("webFlowReady", false)) {
            error(
                cfg.optString("missingReason").ifBlank {
                    "Google OAuth is not ready on Render yet (set GOOGLE_OAUTH_CLIENT with client_secret)."
                }
            )
        }
        val redirect = URLEncoder.encode("heychatbot://auth-callback", "UTF-8")
        "$base/auth/google/start?platform=mobile&redirect_uri=$redirect&include_permissions=true"
    }

    fun exchangeGoogleCode(code: String): Result<MobileUserSession> = runCatching {
        val cleanCode = code.trim()
        require(cleanCode.isNotEmpty()) { "Missing Google authorization code" }
        val base = vault.getHttpApiUrl().takeIf { it.startsWith("https://") }
            ?: error("Render server URL is not configured")
        val res = postJson("$base/auth/google/exchange", JSONObject().put("code", cleanCode))
        val profile = res.getJSONObject("profile")
        val token = res.getString("sessionToken")
        val session = MobileUserSession(
            userId = profile.getString("userId"),
            email = profile.getString("email"),
            displayName = profile.getString("displayName"),
            authProvider = profile.optString("authProvider", "google"),
            sessionToken = token,
        )
        vault.saveSession(session.userId, session.email, session.displayName, session.sessionToken, session.authProvider)
        session
    }

    fun continueWithGoogle(email: String, displayName: String = ""): Result<MobileUserSession> = runCatching {
        val base = vault.getHttpApiUrl()
        if (base.startsWith("https://")) {
            error("Use Google Sign-In in your browser to authenticate.")
        }
        val cleanEmail = email.trim().lowercase()
        require(EMAIL_REGEX.matches(cleanEmail)) { "Enter a valid Google email" }

        val accounts = loadLocalAccounts()
        for (i in 0 until accounts.length()) {
            val item = accounts.getJSONObject(i)
            if (item.optString("email") == cleanEmail) {
                val uid = item.getString("userId")
                val name = item.optString("displayName", uid)
                val token = "local.${randomToken()}"
                vault.saveSession(uid, cleanEmail, name, token, "google")
                return@runCatching MobileUserSession(uid, cleanEmail, name, "google", token)
            }
        }

        val prefix = cleanEmail.substringBefore("@").replace(Regex("[^a-zA-Z0-9_.-]"), "_").take(20)
            .ifBlank { "user" }
        val uid = "${prefix}_${randomHex(2)}"
        val name = displayName.trim().ifBlank { prefix }
        accounts.put(
            JSONObject()
                .put("userId", uid)
                .put("email", cleanEmail)
                .put("displayName", name)
                .put("authProvider", "google")
        )
        vault.saveAccountsJson(accounts.toString())
        val token = "local.${randomToken()}"
        vault.saveSession(uid, cleanEmail, name, token, "google")
        MobileUserSession(uid, cleanEmail, name, "google", token)
    }

    fun requestPasswordReset(email: String): Result<String?> = runCatching {
        val cleanEmail = email.trim().lowercase()
        require(EMAIL_REGEX.matches(cleanEmail)) { "Enter a valid email address" }

        val base = vault.getHttpApiUrl()?.takeIf { it.startsWith("https://") }
        if (base != null) {
            postJson("$base/auth/reset-password/request", JSONObject().put("email", cleanEmail))
            return@runCatching null
        }

        val accounts = loadLocalAccounts()
        val code = (100000 + SecureRandom().nextInt(900000)).toString()
        val expires = System.currentTimeMillis() + 15 * 60_000L
        var found = false
        for (i in 0 until accounts.length()) {
            val item = accounts.getJSONObject(i)
            if (item.optString("email") == cleanEmail) {
                item.put("resetCodeHash", sha256Hex(code))
                item.put("resetExpiresAt", expires)
                found = true
                break
            }
        }
        require(found) { "No account found with that email" }
        vault.saveAccountsJson(accounts.toString())
        code
    }

    fun confirmPasswordReset(email: String, code: String, newPassword: String): Result<Unit> = runCatching {
        val cleanEmail = email.trim().lowercase()
        require(newPassword.length >= 8) { "New password must be at least 8 characters" }

        val base = vault.getHttpApiUrl()?.takeIf { it.startsWith("https://") }
        if (base != null) {
            postJson(
                "$base/auth/reset-password/confirm",
                JSONObject()
                    .put("email", cleanEmail)
                    .put("code", code.trim())
                    .put("newPassword", newPassword)
            )
            return@runCatching
        }

        val accounts = loadLocalAccounts()
        val providedHash = sha256Hex(code.trim())
        val now = System.currentTimeMillis()
        var updated = false
        for (i in 0 until accounts.length()) {
            val item = accounts.getJSONObject(i)
            if (item.optString("email") == cleanEmail) {
                val expectedHash = item.optString("resetCodeHash")
                val exp = item.optLong("resetExpiresAt", 0L)
                require(expectedHash.isNotBlank() && exp >= now && MessageDigest.isEqual(
                    expectedHash.toByteArray(),
                    providedHash.toByteArray()
                )) { "Invalid or expired reset code" }
                item.put("passwordHash", hashPassword(newPassword))
                item.remove("resetCodeHash")
                item.remove("resetExpiresAt")
                updated = true
                break
            }
        }
        require(updated) { "Account not found" }
        vault.saveAccountsJson(accounts.toString())
    }

    fun updateProfile(
        displayName: String,
        preferences: UserAlarmPreferences,
    ): Result<MobileUserSession> = runCatching {
        val current = currentSession() ?: error("Not signed in")
        val cleanName = displayName.trim().ifBlank { current.userId }.take(60)
        vault.savePreferences(preferences)

        val base = vault.getHttpApiUrl()?.takeIf { it.startsWith("https://") }
        if (base != null) {
            putJson(
                "$base/auth/profile",
                JSONObject()
                    .put("displayName", cleanName)
                    .put("activeProfile", preferences.activeProfile)
                    .put("alarmLeadMinutes", preferences.alarmLeadMinutes)
                    .put("autoOpenMeetingLink", preferences.autoOpenMeetingLink)
                    .put("accentColorHex", preferences.accentColorHex)
                    .put("mailCalendarMode", preferences.mailCalendarMode),
                bearerToken = current.sessionToken,
            )
        }

        val accounts = loadLocalAccounts()
        for (i in 0 until accounts.length()) {
            val item = accounts.getJSONObject(i)
            if (item.optString("userId") == current.userId) {
                item.put("displayName", cleanName)
                break
            }
        }
        vault.saveAccountsJson(accounts.toString())
        vault.saveSession(current.userId, current.email, cleanName, current.sessionToken, current.authProvider)
        current.copy(displayName = cleanName)
    }

    fun verifySessionWithServer(): Boolean {
        val current = currentSession() ?: return false
        val base = vault.getHttpApiUrl().takeIf { it.startsWith("https://") } ?: return true
        if (current.sessionToken.startsWith("local.")) {
            vault.logoutSession()
            return false
        }
        val req = Request.Builder()
            .url("$base/auth/profile")
            .addHeader("Authorization", "Bearer ${current.sessionToken}")
            .get()
            .build()
        return runCatching {
            httpClient.newCall(req).execute().use { resp ->
                if (resp.code == 401 || resp.code == 403 || resp.code == 404) {
                    vault.logoutSession()
                    return false
                }
                if (resp.isSuccessful) {
                    val parsed = runCatching { JSONObject(resp.body?.string().orEmpty()) }.getOrNull()
                    val profile = parsed?.optJSONObject("profile")
                    if (profile != null) {
                        vault.saveSession(
                            profile.optString("userId", current.userId),
                            profile.optString("email", current.email),
                            profile.optString("displayName", current.displayName),
                            current.sessionToken,
                            profile.optString("authProvider", current.authProvider),
                        )
                    }
                }
                true
            }
        }.getOrElse { true }
    }

    fun changePassword(currentPassword: String, newPassword: String): Result<Unit> = runCatching {
        val current = currentSession() ?: error("Not signed in")
        require(newPassword.length >= 8) { "New password must be at least 8 characters" }
        val base = vault.getHttpApiUrl().takeIf { it.startsWith("https://") }
            ?: error("Render server URL is not configured")
        sendJson(
            "POST",
            "$base/auth/change-password",
            JSONObject()
                .put("currentPassword", currentPassword)
                .put("newPassword", newPassword),
            bearerToken = current.sessionToken,
        )
    }

    fun logout() {
        vault.logoutSession()
    }

    private fun loadLocalAccounts(): JSONArray {
        val raw = vault.getAccountsJson() ?: return JSONArray()
        return runCatching { JSONArray(raw) }.getOrElse { JSONArray() }
    }

    private fun getJson(url: String): JSONObject {
        val req = Request.Builder().url(url).get().build()
        httpClient.newCall(req).execute().use { resp ->
            val raw = resp.body?.string().orEmpty()
            val parsed = runCatching { JSONObject(raw) }.getOrElse { JSONObject() }
            if (!resp.isSuccessful) {
                val msg = parsed.optString("error").ifBlank { parsed.optString("detail") }
                    .ifBlank { "Request failed (HTTP ${resp.code})" }
                error(msg)
            }
            return parsed
        }
    }

    private fun postJson(url: String, body: JSONObject): JSONObject = sendJson("POST", url, body, null)

    private fun putJson(url: String, body: JSONObject, bearerToken: String): JSONObject =
        sendJson("PUT", url, body, bearerToken)

    private fun sendJson(method: String, url: String, body: JSONObject, bearerToken: String?): JSONObject {
        val reqBuilder = Request.Builder()
            .url(url)
            .method(method, body.toString().toRequestBody("application/json".toMediaType()))
        if (!bearerToken.isNullOrBlank()) {
            reqBuilder.addHeader("Authorization", "Bearer $bearerToken")
        }
        httpClient.newCall(reqBuilder.build()).execute().use { resp ->
            val raw = resp.body?.string().orEmpty()
            val parsed = runCatching { JSONObject(raw) }.getOrElse { JSONObject() }
            if (!resp.isSuccessful) {
                val msg = parsed.optString("error").ifBlank { parsed.optString("detail") }
                    .ifBlank { "Request failed (HTTP ${resp.code})" }
                error(msg)
            }
            return parsed
        }
    }

    companion object {
        private val USER_ID_REGEX = Regex("^[a-zA-Z0-9_.-]{3,32}$")
        private val EMAIL_REGEX = Regex("^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\\.[A-Za-z]{2,}$")
        private const val PBKDF2_ITERS = 120_000

        internal fun hashPassword(password: String): String {
            val salt = ByteArray(16).also { SecureRandom().nextBytes(it) }
            val spec = PBEKeySpec(password.toCharArray(), salt, PBKDF2_ITERS, 256)
            val hash = SecretKeyFactory.getInstance("PBKDF2WithHmacSHA256").generateSecret(spec).encoded
            val enc = Base64.getEncoder()
            return "pbkdf2_sha256\$$PBKDF2_ITERS\$${enc.encodeToString(salt)}\$${enc.encodeToString(hash)}"
        }

        internal fun verifyPassword(password: String, stored: String): Boolean {
            val parts = stored.split("$")
            if (parts.size != 4 || parts[0] != "pbkdf2_sha256") return false
            val iters = parts[1].toIntOrNull() ?: return false
            val dec = Base64.getDecoder()
            val salt = dec.decode(parts[2])
            val expected = dec.decode(parts[3])
            val spec = PBEKeySpec(password.toCharArray(), salt, iters, expected.size * 8)
            val actual = SecretKeyFactory.getInstance("PBKDF2WithHmacSHA256").generateSecret(spec).encoded
            return MessageDigest.isEqual(actual, expected)
        }

        private fun sha256Hex(value: String): String =
            MessageDigest.getInstance("SHA-256")
                .digest(value.toByteArray(Charsets.UTF_8))
                .joinToString("") { "%02x".format(it) }

        private fun randomHex(byteCount: Int): String =
            ByteArray(byteCount).also { SecureRandom().nextBytes(it) }
                .joinToString("") { "%02x".format(it) }

        private fun randomToken(): String =
            Base64.getUrlEncoder().withoutPadding().encodeToString(
                ByteArray(24).also { SecureRandom().nextBytes(it) }
            )
    }
}
