package com.heychatbot.mobile.network

import android.os.Build
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import org.json.JSONArray
import org.json.JSONObject
import java.net.InetAddress
import java.net.URI
import java.nio.charset.StandardCharsets
import java.util.Base64
import java.util.concurrent.TimeUnit
import javax.crypto.Mac
import javax.crypto.spec.SecretKeySpec

data class TriageAlert(
    val messageId: String,
    val category: String,
    val summary: String,
    val meetingUrl: String?,
)

data class CalendarMeeting(
    val eventId: String,
    val title: String,
    val startIso: String,
    val meetingUrl: String?,
)

/**
 * Connects Android client to AWS API Gateway WebSocket API using an HMAC-SHA256
 * signed bearer token and receives triage alerts, calendar updates, and
 * single-use Gemini Live ephemeral tokens.
 */
class AwsWebSocketClient(
    private val onStatusChange: (String) -> Unit,
    private val onTriageAlert: (TriageAlert) -> Unit,
    private val onCalendarSync: (List<CalendarMeeting>) -> Unit,
    private val onEphemeralGeminiToken: (String) -> Unit,
) {
    private val httpClient = OkHttpClient.Builder()
        .pingInterval(240, TimeUnit.SECONDS)
        .build()

    private var webSocket: WebSocket? = null

    fun connect(wsUrl: String, signingKey: String) {
        disconnect()
        val bearer = createSignedBearerToken(signingKey, subject = "android-${Build.MODEL}")
        val request = Request.Builder()
            .url(wsUrl)
            .addHeader("Authorization", "Bearer $bearer")
            .build()

        onStatusChange("Connecting...")
        webSocket = httpClient.newWebSocket(request, object : WebSocketListener() {
            override fun onOpen(webSocket: WebSocket, response: Response) {
                onStatusChange("Connected")
            }

            override fun onMessage(webSocket: WebSocket, text: String) {
                handlePayload(text)
            }

            override fun onClosed(webSocket: WebSocket, code: Int, reason: String) {
                onStatusChange("Disconnected")
            }

            override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) {
                onStatusChange("Disconnected (${t.message ?: "error"})")
            }
        })
    }

    fun requestEphemeralGeminiToken() {
        webSocket?.send("""{"action":"get_gemini_token"}""")
    }

    fun disconnect() {
        webSocket?.close(1000, "User disconnected")
        webSocket = null
        onStatusChange("Idle")
    }

    private fun handlePayload(text: String) {
        val json = runCatching { JSONObject(text) }.getOrNull() ?: return
        when (json.optString("action")) {
            "gmail_triage" -> {
                val url = json.optString("meetingUrl").takeIf { isTrustedMeetingOrMailUrl(it) }
                onTriageAlert(
                    TriageAlert(
                        messageId = json.optString("messageId"),
                        category = json.optString("category"),
                        summary = json.optString("summary"),
                        meetingUrl = url,
                    )
                )
            }
            "calendar_sync" -> {
                val arr = json.optJSONArray("events") ?: JSONArray()
                val meetings = buildList {
                    for (i in 0 until arr.length()) {
                        val obj = arr.optJSONObject(i) ?: continue
                        val url = obj.optString("meetingUrl").takeIf { isTrustedMeetingOrMailUrl(it) }
                        add(
                            CalendarMeeting(
                                eventId = obj.optString("eventId"),
                                title = obj.optString("title"),
                                startIso = obj.optString("startIso"),
                                meetingUrl = url,
                            )
                        )
                    }
                }
                onCalendarSync(meetings)
            }
            "gemini_token" -> {
                val token = json.optString("token")
                if (token.isNotBlank()) {
                    onEphemeralGeminiToken(token)
                }
            }
        }
    }

    companion object {
        private val TRUSTED_HOSTS = setOf(
            "meet.google.com",
            "mail.google.com",
            "calendar.google.com",
        )
        private val TRUSTED_SUFFIXES = listOf(
            "zoom.us",
            "teams.microsoft.com",
            "codeforces.com",
            "leetcode.com",
        )

        fun isTrustedMeetingOrMailUrl(raw: String?): Boolean {
            if (raw.isNullOrBlank()) return false
            val trimmed = raw.trim()
            if (trimmed.contains('\r') || trimmed.contains('\n')) return false
            val uri = runCatching { URI(trimmed) }.getOrNull() ?: return false
            if (!"https".equals(uri.scheme, ignoreCase = true)) return false
            if (!uri.userInfo.isNullOrEmpty()) return false
            if (uri.port !in listOf(-1, 443)) return false
            val host = uri.host?.lowercase()?.trimEnd('.') ?: return false
            if (host.all { it.isDigit() || it == '.' } || host.contains(':')) return false
            val looksNumericIp = runCatching {
                InetAddress.getByName(host)
                host.matches(Regex("^\\d+\\.\\d+\\.\\d+\\.\\d+$"))
            }.getOrDefault(false)
            if (looksNumericIp) return false
            if (host in TRUSTED_HOSTS) return true
            return TRUSTED_SUFFIXES.any { host == it || host.endsWith(".$it") }
        }

        fun createSignedBearerToken(
            signingKey: String,
            subject: String,
            ttlSeconds: Long = 300L,
        ): String {
            val now = System.currentTimeMillis() / 1000L
            val payload = JSONObject()
                .put("exp", now + ttlSeconds)
                .put("iat", now)
                .put("sub", subject)
                .toString()
            val encoder = Base64.getUrlEncoder().withoutPadding()
            val payloadB64 = encoder.encodeToString(payload.toByteArray(StandardCharsets.UTF_8))

            val mac = Mac.getInstance("HmacSHA256")
            mac.init(SecretKeySpec(signingKey.toByteArray(StandardCharsets.UTF_8), "HmacSHA256"))
            val sigBytes = mac.doFinal(payloadB64.toByteArray(StandardCharsets.US_ASCII))
            val sigB64 = encoder.encodeToString(sigBytes)
            return "$payloadB64.$sigB64"
        }
    }
}
