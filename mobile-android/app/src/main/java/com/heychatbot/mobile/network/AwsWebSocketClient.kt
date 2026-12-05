package com.heychatbot.mobile.network

import android.os.Build
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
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

data class AssistantAction(
    val type: String,
    val label: String,
    val target: String,
)

data class AssistantChatResponse(
    val reply: String,
    val actions: List<AssistantAction> = emptyList(),
    val error: String? = null,
)

/**
 * Connects Android client to Render / AWS WebSocket API using an HMAC-SHA256
 * signed bearer token and receives triage alerts, calendar updates, AI replies,
 * and single-use Gemini Live ephemeral tokens.
 */
class AwsWebSocketClient(
    private val onStatusChange: (String) -> Unit,
    private val onTriageAlert: (TriageAlert) -> Unit,
    private val onCalendarSync: (List<CalendarMeeting>) -> Unit,
    private val onEphemeralGeminiToken: (String) -> Unit,
    private val onAiReply: ((AssistantChatResponse) -> Unit)? = null,
) {
    private val httpClient = OkHttpClient.Builder()
        .connectTimeout(15, TimeUnit.SECONDS)
        .readTimeout(30, TimeUnit.SECONDS)
        .pingInterval(240, TimeUnit.SECONDS)
        .build()

    private var webSocket: WebSocket? = null

    fun connect(wsUrl: String, signingKey: String) {
        disconnect()
        val trimmed = signingKey.trim()
        val bearer = if (!trimmed.startsWith("local.") && trimmed.split(".").size == 2) {
            trimmed
        } else {
            createSignedBearerToken(trimmed, subject = "android-${Build.MODEL}")
        }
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

    fun sendAiPromptOverWs(prompt: String): Boolean {
        val socket = webSocket ?: return false
        val body = JSONObject().put("action", "ai_chat").put("prompt", prompt).toString()
        return socket.send(body)
    }

    fun fetchDeviceSessionToken(backendHttpUrl: String, label: String = "android"): String? {
        val base = deriveHttpBaseUrl(backendHttpUrl) ?: return null
        val reqBody = JSONObject().put("deviceLabel", label).toString()
            .toRequestBody("application/json".toMediaType())
        val req = Request.Builder()
            .url("$base/auth/device-session")
            .post(reqBody)
            .build()
        return runCatching {
            httpClient.newCall(req).execute().use { resp ->
                if (!resp.isSuccessful) return null
                val raw = resp.body?.string().orEmpty()
                JSONObject(raw).optString("sessionToken").takeIf { it.isNotBlank() }
            }
        }.getOrNull()
    }

    fun sendAiChat(
        backendHttpUrl: String,
        authToken: String,
        prompt: String,
        localContext: String = "",
    ): AssistantChatResponse {
        val wakeRegex = Regex("(?i)^\\s*(?:hi|hello|hey)?[\\s,]*hey\\s+chat\\s*bot[!.,?\\s]*$")
        if (wakeRegex.matches(prompt)) {
            return AssistantChatResponse(
                reply = "Hey! I'm Hey Chatbot, right here and listening. Ask me anything, save staff notes locally, or set a wakeup alarm.",
                actions = listOf(
                    AssistantAction("save_discussion", "Save Note Locally", ""),
                    AssistantAction("schedule_test_alarm", "Ring Wakeup Alarm (5s)", "5"),
                ),
            )
        }
        val base = deriveHttpBaseUrl(backendHttpUrl)
            ?: return AssistantChatResponse(
                reply = "Unable to reach backend service.",
                error = "Missing backend URL",
            )
        var bearer = when {
            authToken.startsWith("local.") -> ""
            authToken.contains(".") -> authToken
            authToken.isNotBlank() -> createSignedBearerToken(authToken, subject = "android-${Build.MODEL}")
            else -> ""
        }
        if (bearer.isBlank()) {
            bearer = fetchDeviceSessionToken(base).orEmpty()
        }
        if (bearer.isBlank()) {
            return AssistantChatResponse(
                reply = "Could not authorize with Render backend.",
                error = "Missing auth token",
            )
        }

        val reqBody = JSONObject()
            .put("prompt", prompt)
            .put("localContext", localContext.take(2000))
            .toString()
            .toRequestBody("application/json".toMediaType())
        fun postWith(tok: String): AssistantChatResponse? {
            val req = Request.Builder()
                .url("$base/ai/chat")
                .addHeader("Authorization", "Bearer $tok")
                .post(reqBody)
                .build()
            httpClient.newCall(req).execute().use { resp ->
                if (resp.code == 401) return null
                val raw = resp.body?.string().orEmpty()
                val json = runCatching { JSONObject(raw) }.getOrElse { JSONObject() }
                return if (!resp.isSuccessful) {
                    val err = json.optString("error").ifBlank { "Server returned HTTP ${resp.code}" }
                    AssistantChatResponse(reply = err, error = err)
                } else {
                    parseAiResponse(json)
                }
            }
        }

        return runCatching {
            postWith(bearer) ?: run {
                val fresh = fetchDeviceSessionToken(base)
                    ?: return@run AssistantChatResponse(reply = "Session expired.", error = "Unauthorized")
                postWith(fresh) ?: AssistantChatResponse(reply = "Unauthorized on Render.", error = "Unauthorized")
            }
        }.getOrElse { err ->
            AssistantChatResponse(
                reply = "Could not reach Render AI server: ${err.message ?: "network error"}",
                error = err.message ?: "network error",
            )
        }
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
            "ai_reply" -> {
                onAiReply?.invoke(parseAiResponse(json))
            }
        }
    }

    private fun parseAiResponse(json: JSONObject): AssistantChatResponse {
        val reply = json.optString("reply").ifBlank { "Ready to assist." }
        val arr = json.optJSONArray("actions") ?: JSONArray()
        val actions = buildList {
            for (i in 0 until arr.length()) {
                val o = arr.optJSONObject(i) ?: continue
                val type = o.optString("type")
                val label = o.optString("label").ifBlank { type }
                val target = o.optString("target")
                if (type.isNotBlank()) {
                    add(AssistantAction(type = type, label = label, target = target))
                }
            }
        }
        return AssistantChatResponse(reply = reply, actions = actions)
    }

    companion object {
        fun deriveHttpBaseUrl(rawUrl: String?): String? {
            val clean = rawUrl?.trim()?.trimEnd('/') ?: return null
            if (clean.isBlank()) return null
            return when {
                clean.startsWith("https://", ignoreCase = true) -> clean.removeSuffix("/ws")
                clean.startsWith("wss://", ignoreCase = true) ->
                    "https://${clean.removePrefix("wss://").removeSuffix("/ws")}"
                else -> null
            }
        }

        fun deriveWsUrl(rawUrl: String?): String? {
            val clean = rawUrl?.trim()?.trimEnd('/') ?: return null
            if (clean.isBlank()) return null
            return when {
                clean.startsWith("wss://", ignoreCase = true) -> clean
                clean.startsWith("https://", ignoreCase = true) ->
                    "wss://${clean.removePrefix("https://")}/ws"
                else -> null
            }
        }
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
