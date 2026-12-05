package com.heychatbot.mobile.overlay

import android.Manifest
import android.app.Activity
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.content.pm.ServiceInfo
import android.graphics.Bitmap
import android.graphics.Color
import android.graphics.Outline
import android.graphics.PixelFormat
import android.graphics.drawable.GradientDrawable
import android.hardware.display.DisplayManager
import android.hardware.display.VirtualDisplay
import android.media.ImageReader
import android.media.projection.MediaProjection
import android.media.projection.MediaProjectionManager
import android.net.ConnectivityManager
import android.net.NetworkCapabilities
import android.net.Uri
import android.os.Build
import android.os.Handler
import android.os.IBinder
import android.os.Looper
import android.provider.Settings
import android.view.Gravity
import android.view.MotionEvent
import android.view.View
import android.view.ViewOutlineProvider
import android.view.WindowManager
import android.widget.Button
import android.widget.EditText
import android.widget.ImageButton
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import androidx.core.app.NotificationCompat
import androidx.core.content.ContextCompat
import com.heychatbot.mobile.R
import com.heychatbot.mobile.alarms.MeetingAlarmScheduler
import com.heychatbot.mobile.network.AssistantAction
import com.heychatbot.mobile.network.AwsWebSocketClient
import com.heychatbot.mobile.security.SecureVault
import com.heychatbot.mobile.storage.DiscussionsStore
import com.heychatbot.mobile.voice.VoiceCallManager
import java.io.ByteArrayOutputStream
import java.util.concurrent.Executors

/**
 * Floating draggable "Sound Orb" overlay rendered over other Android apps.
 * When tapped, lets the user grab the current screen frame in memory, pass it
 * to Gemini AI, extract trusted links, and open allowlisted pages.
 */
class FloatingAssistantService : Service() {

    private lateinit var windowManager: WindowManager
    private var rootOverlayView: LinearLayout? = null
    private var expandedPanel: LinearLayout? = null
    private var statusLabel: TextView? = null
    private var linksContainer: LinearLayout? = null

    private var mediaProjection: MediaProjection? = null
    private var ephemeralToken: String? = null
    private var backendHttpUrl: String? = null
    private var backendAuthToken: String? = null
    private var voiceCallManager: VoiceCallManager? = null
    private var callOverlayBtn: Button? = null
    private val ioExecutor = Executors.newSingleThreadExecutor()
    private val mainHandler = Handler(Looper.getMainLooper())

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (intent?.action == ACTION_STOP) {
            stopSelf()
            return START_NOT_STICKY
        }

        if (!Settings.canDrawOverlays(this)) {
            stopSelf()
            return START_NOT_STICKY
        }

        val hasMic = ContextCompat.checkSelfPermission(this, Manifest.permission.RECORD_AUDIO) ==
            PackageManager.PERMISSION_GRANTED
        ephemeralToken = intent?.getStringExtra(EXTRA_GEMINI_TOKEN) ?: ephemeralToken
        val vault = SecureVault(this)
        backendHttpUrl = intent?.getStringExtra(EXTRA_BACKEND_URL) ?: vault.getHttpApiUrl() ?: backendHttpUrl
        backendAuthToken = intent?.getStringExtra(EXTRA_BACKEND_AUTH_TOKEN)
            ?: vault.getSessionToken()
            ?: vault.getWsAuthToken()
            ?: backendAuthToken
        val resultCode = intent?.getIntExtra(EXTRA_PROJECTION_RESULT_CODE, Activity.RESULT_CANCELED)
            ?: Activity.RESULT_CANCELED
        val projectionData: Intent? = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            intent?.getParcelableExtra(EXTRA_PROJECTION_DATA, Intent::class.java)
        } else {
            @Suppress("DEPRECATION")
            intent?.getParcelableExtra(EXTRA_PROJECTION_DATA)
        }

        val hasProjection = resultCode == Activity.RESULT_OK && projectionData != null
        if (!hasMic && !hasProjection && Build.VERSION.SDK_INT >= Build.VERSION_CODES.UPSIDE_DOWN_CAKE) {
            stopSelf()
            return START_NOT_STICKY
        }
        startForegroundNotification(hasProjection, hasMic)

        if (hasProjection && mediaProjection == null) {
            val mgr = getSystemService(Context.MEDIA_PROJECTION_SERVICE) as MediaProjectionManager
            mediaProjection = mgr.getMediaProjection(resultCode, projectionData!!)
        }

        if (rootOverlayView == null) {
            attachFloatingOrb()
        }
        isRunning = true
        if (hasMic && vault.getPreferences().autoWakeListen && voiceCallManager?.isCallActive != true) {
            ensureVoiceSpeaker().startCall(wakeOnly = true)
        }
        return START_STICKY
    }

    private fun startForegroundNotification(withMediaProjection: Boolean, withMicrophone: Boolean) {
        val mgr = getSystemService(NotificationManager::class.java)
        val channel = NotificationChannel(
            CHANNEL_ID,
            "Floating AI Sound Orb",
            NotificationManager.IMPORTANCE_LOW,
        )
        mgr.createNotificationChannel(channel)

        val notification = NotificationCompat.Builder(this, CHANNEL_ID)
            .setSmallIcon(android.R.drawable.ic_btn_speak_now)
            .setContentTitle("Hey Chatbot Floating Orb")
            .setContentText("Listening for your wake phrase across apps — tap orb to ask or guide")
            .setOngoing(true)
            .build()

        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            var fgsType = 0
            if (withMicrophone) fgsType = fgsType or ServiceInfo.FOREGROUND_SERVICE_TYPE_MICROPHONE
            if (withMediaProjection) fgsType = fgsType or ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PROJECTION
            if (fgsType != 0) {
                startForeground(NOTIFICATION_ID, notification, fgsType)
            } else {
                startForeground(NOTIFICATION_ID, notification)
            }
        } else if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q && withMediaProjection) {
            startForeground(
                NOTIFICATION_ID,
                notification,
                ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PROJECTION,
            )
        } else {
            startForeground(NOTIFICATION_ID, notification)
        }
    }

    private fun attachFloatingOrb() {
        windowManager = getSystemService(Context.WINDOW_SERVICE) as WindowManager
        val overlayType = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY
        } else {
            @Suppress("DEPRECATION")
            WindowManager.LayoutParams.TYPE_PHONE
        }

        val density = resources.displayMetrics.density
        val orbSizePx = (60f * density).toInt()
        val orbPrefs = getSharedPreferences("heychatbot_orb_pos", Context.MODE_PRIVATE)
        val panelWidth = (resources.displayMetrics.widthPixels * 0.90f).toInt().coerceAtLeast(620)
        val params = WindowManager.LayoutParams(
            WindowManager.LayoutParams.WRAP_CONTENT,
            WindowManager.LayoutParams.WRAP_CONTENT,
            overlayType,
            WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE,
            PixelFormat.TRANSLUCENT,
        ).apply {
            gravity = Gravity.BOTTOM or Gravity.END
            x = orbPrefs.getInt("orb_x", 24)
            y = orbPrefs.getInt("orb_y", 140)
        }

        val container = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.END
        }

        val orbButton = ImageButton(this).apply {
            layoutParams = LinearLayout.LayoutParams(orbSizePx, orbSizePx)
            setImageResource(R.drawable.ic_hey_chatbot_logo)
            scaleType = ImageView.ScaleType.CENTER_CROP
            contentDescription = "Hey Chatbot Floating Assistant"
            val p = (6f * density).toInt()
            setPadding(p, p, p, p)
            background = GradientDrawable().apply {
                shape = GradientDrawable.OVAL
                setColor(Color.parseColor("#0F172A"))
                setStroke((2.5f * density).toInt().coerceAtLeast(3), Color.parseColor("#10B981"))
            }
            clipToOutline = true
            outlineProvider = object : ViewOutlineProvider() {
                override fun getOutline(view: View, outline: Outline) {
                    outline.setOval(0, 0, view.width, view.height)
                }
            }
        }

        val panel = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            visibility = View.GONE
            layoutParams = LinearLayout.LayoutParams(panelWidth, LinearLayout.LayoutParams.WRAP_CONTENT).apply {
                bottomMargin = 14
            }
            setPadding(28, 24, 28, 24)
            background = GradientDrawable().apply {
                cornerRadius = 28f
                setColor(Color.parseColor("#0F172A"))
                setStroke(3, Color.parseColor("#10B981"))
            }
        }

        val headerText = TextView(this).apply {
            text = "Hey Chatbot • Quick Assistant"
            setTextColor(Color.parseColor("#10B981"))
            textSize = 15f
            setPadding(0, 0, 0, 8)
        }

        val label = TextView(this).apply {
            text = "Ask the server AI, trigger a wakeup alarm, or grab the current screen."
            setTextColor(Color.WHITE)
            textSize = 13f
            setPadding(0, 0, 0, 12)
        }

        val responseScroll = ScrollView(this).apply {
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            )
            addView(label)
        }

        val promptInput = EditText(this).apply {
            hint = "Ask AI (e.g., open Meet, set alarm)..."
            setHintTextColor(Color.parseColor("#94A3B8"))
            setTextColor(Color.WHITE)
            textSize = 13f
            setPadding(20, 16, 20, 16)
            background = GradientDrawable().apply {
                cornerRadius = 16f
                setColor(Color.parseColor("#162033"))
                setStroke(2, Color.parseColor("#263449"))
            }
        }

        val linksBox = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(0, 8, 0, 8)
        }

        val askAiBtn = Button(this).apply {
            text = "Ask Server AI & Run Action"
            setTextColor(Color.parseColor("#04120C"))
            background = GradientDrawable().apply {
                cornerRadius = 14f
                setColor(Color.parseColor("#10B981"))
            }
            setOnClickListener {
                val q = promptInput.text?.toString()?.trim().orEmpty()
                handleAskServerAi(q.ifBlank { "Open Google Meet or check my alarms" })
            }
        }

        val voiceBtn = Button(this).apply {
            text = "Call HeyChatbot (Voice)"
            setTextColor(Color.parseColor("#04111A"))
            background = GradientDrawable().apply {
                cornerRadius = 14f
                setColor(Color.parseColor("#38BDF8"))
            }
            setOnClickListener { toggleOverlayVoiceCall() }
        }
        callOverlayBtn = voiceBtn

        val grabBtn = Button(this).apply {
            text = "Guide Me (Observe Screen & Speak)"
            setTextColor(Color.WHITE)
            background = GradientDrawable().apply {
                cornerRadius = 14f
                setColor(Color.parseColor("#1E293B"))
            }
            setOnClickListener {
                val q = promptInput.text?.toString()?.trim().orEmpty()
                handleGrabScreenAndAnalyze(
                    customQuestion = q.ifBlank { null },
                    speakOut = true,
                )
            }
        }

        val closeBtn = Button(this).apply {
            text = "Hide Floating Assistant"
            setTextColor(Color.parseColor("#94A3B8"))
            background = GradientDrawable().apply {
                cornerRadius = 14f
                setColor(Color.parseColor("#0B1220"))
            }
            setOnClickListener { stopSelf() }
        }

        panel.addView(headerText)
        panel.addView(responseScroll)
        panel.addView(promptInput)
        panel.addView(voiceBtn)
        panel.addView(askAiBtn)
        panel.addView(grabBtn)
        panel.addView(linksBox)
        panel.addView(closeBtn)

        // Dock panel above the orb at the base of the screen
        container.addView(panel)
        container.addView(orbButton)

        var startX = 0
        var startY = 0
        var touchX = 0f
        var touchY = 0f
        var moved = false

        orbButton.setOnTouchListener { _, event ->
            when (event.action) {
                MotionEvent.ACTION_DOWN -> {
                    startX = params.x
                    startY = params.y
                    touchX = event.rawX
                    touchY = event.rawY
                    moved = false
                    true
                }
                MotionEvent.ACTION_MOVE -> {
                    val dx = (touchX - event.rawX).toInt()
                    val dy = (touchY - event.rawY).toInt()
                    if (kotlin.math.abs(dx) > 8 || kotlin.math.abs(dy) > 8) {
                        moved = true
                        params.x = (startX + dx).coerceAtLeast(0)
                        params.y = (startY + dy).coerceAtLeast(40)
                        windowManager.updateViewLayout(container, params)
                    }
                    true
                }
                MotionEvent.ACTION_UP -> {
                    if (moved) {
                        orbPrefs.edit()
                            .putInt("orb_x", params.x)
                            .putInt("orb_y", params.y)
                            .apply()
                    } else {
                        val opening = panel.visibility != View.VISIBLE
                        panel.visibility = if (opening) View.VISIBLE else View.GONE
                        params.flags = if (opening) {
                            params.flags and WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE.inv()
                        } else {
                            params.flags or WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE
                        }
                        windowManager.updateViewLayout(container, params)
                    }
                    true
                }
                else -> false
            }
        }

        windowManager.addView(container, params)
        rootOverlayView = container
        expandedPanel = panel
        statusLabel = label
        linksContainer = linksBox
    }

    private fun ensureVoiceSpeaker(): VoiceCallManager {
        return voiceCallManager ?: VoiceCallManager(
            context = this,
            onStateChanged = { state ->
                mainHandler.post {
                    statusLabel?.text = "Voice: $state"
                    callOverlayBtn?.text = if (state == "Idle") "Call HeyChatbot (Voice)" else "End Voice Call ($state)"
                }
            },
            onSpokenQuery = { spoken ->
                handleAskServerAi(spoken, speakReply = true)
            },
            wakePhraseProvider = { SecureVault(this).getPreferences().customWakePhrase },
        ).also { voiceCallManager = it }
    }

    private fun isDeviceOnline(): Boolean {
        val cm = getSystemService(Context.CONNECTIVITY_SERVICE) as? ConnectivityManager ?: return false
        val net = cm.activeNetwork ?: return false
        val caps = cm.getNetworkCapabilities(net) ?: return false
        return caps.hasCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET)
    }

    private fun speakStatus(text: String) {
        statusLabel?.text = text
        ensureVoiceSpeaker().speakReply(text)
    }

    private fun toggleOverlayVoiceCall() {
        val existing = voiceCallManager
        if (existing != null && existing.isCallActive) {
            existing.stopCall()
            callOverlayBtn?.text = "Call HeyChatbot (Voice)"
            return
        }
        if (ContextCompat.checkSelfPermission(this, Manifest.permission.RECORD_AUDIO) !=
            PackageManager.PERMISSION_GRANTED
        ) {
            speakStatus("Microphone permission is needed to talk to Hey Chatbot.")
            return
        }
        ensureVoiceSpeaker().startCall()
    }

    private fun handleAskServerAi(question: String, speakReply: Boolean = false) {
        val currentPrefs = SecureVault(this).getPreferences()
        val normQ = question.trim().lowercase().replace(Regex("[^a-z0-9\\s]"), " ").replace(Regex("\\s+"), " ").trim()
        val normWake = currentPrefs.customWakePhrase.lowercase().replace(Regex("[^a-z0-9\\s]"), " ").replace(Regex("\\s+"), " ").trim()
        if (question == VoiceCallManager.WAKE_ONLY_SIGNAL || (normWake.isNotBlank() && normQ == normWake) || normQ == "hey chatbot" || normQ == "heychatbot" || normQ == "hey chat bot") {
            mainHandler.post {
                statusLabel?.text = currentPrefs.customWakeReply
                ensureVoiceSpeaker().speakReply(currentPrefs.customWakeReply, openSingleTurnAfterSpeak = true)
            }
            return
        }
        if (!isDeviceOnline()) {
            speakStatus(ScreenGrabAnalyzer.OFFLINE_MESSAGE)
            return
        }
        val lower = question.lowercase()
        val wantsGuidance = listOf("guide", "help", "this", "screen", "what do", "how do", "observe", "next step")
            .any { it in lower }
        if (wantsGuidance && mediaProjection != null) {
            handleGrabScreenAndAnalyze(customQuestion = question, speakOut = true)
            return
        }

        val base = AwsWebSocketClient.deriveHttpBaseUrl(backendHttpUrl)
            ?: "https://hey-chatbot-backend.onrender.com"
        val rawAuth = backendAuthToken.orEmpty()
        statusLabel?.text = "Hey Chatbot is thinking..."
        ioExecutor.execute {
            val store = DiscussionsStore(this)
            val uid = SecureVault(this).getSessionUserId() ?: "orb_user"
            val ctx = store.buildLocalContextSummary(uid)
            val helper = AwsWebSocketClient({}, {}, {}, {})
            val resp = helper.sendAiChat(base, rawAuth, question, ctx)
            val spokenText = if (resp.error != null && (resp.reply.contains("Could not reach", ignoreCase = true) || !isDeviceOnline())) {
                ScreenGrabAnalyzer.OFFLINE_MESSAGE
            } else {
                resp.reply
            }
            val thread = store.getOrCreateChatThread(uid)
            store.appendMessage(thread.discussionId, "user", question)
            store.appendMessage(thread.discussionId, "assistant", spokenText)
            mainHandler.post {
                statusLabel?.text = spokenText
                renderAssistantActions(resp.actions)
                if (speakReply || wantsGuidance || spokenText == ScreenGrabAnalyzer.OFFLINE_MESSAGE) {
                    ensureVoiceSpeaker().speakReply(spokenText)
                }
            }
        }
    }

    private fun renderAssistantActions(actions: List<AssistantAction>) {
        val box = linksContainer ?: return
        box.removeAllViews()
        for (act in actions) {
            val btn = Button(this).apply {
                text = act.label
                setTextColor(Color.WHITE)
                background = GradientDrawable().apply {
                    cornerRadius = 12f
                    setColor(Color.parseColor("#1D4ED8"))
                }
                setOnClickListener {
                    when (act.type) {
                        "open_url" -> if (AwsWebSocketClient.isTrustedMeetingOrMailUrl(act.target)) {
                            startActivity(
                                Intent(Intent.ACTION_VIEW, Uri.parse(act.target)).apply {
                                    addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                                }
                            )
                        }
                        "schedule_test_alarm" -> {
                            MeetingAlarmScheduler.scheduleTestAlarm(this@FloatingAssistantService, 5)
                            statusLabel?.text = "Alarm scheduled to ring in 5 seconds."
                        }
                        "save_discussion" -> {
                            val store = DiscussionsStore(this@FloatingAssistantService)
                            val uid = SecureVault(this@FloatingAssistantService).getSessionUserId() ?: "orb_user"
                            val note = act.target.trim().ifBlank { statusLabel?.text?.toString() ?: "Saved from Floating Orb" }
                            store.createDiscussion(uid, note.take(64), "GENERAL", note)
                            statusLabel?.text = "Saved locally to device discussions."
                        }
                        "stop_orb" -> stopSelf()
                    }
                }
            }
            box.addView(btn)
        }
    }

    private fun handleGrabScreenAndAnalyze(customQuestion: String? = null, speakOut: Boolean = true) {
        if (!isDeviceOnline()) {
            speakStatus(ScreenGrabAnalyzer.OFFLINE_MESSAGE)
            return
        }
        val projection = mediaProjection
        if (projection == null) {
            val msg = "Enable Screen Grab in Hey Chatbot so I can observe your screen and guide you."
            speakStatus(msg)
            return
        }
        val token = ephemeralToken.orEmpty()
        val rawAuth = backendAuthToken.orEmpty()
        val bearer = if (rawAuth.contains(".")) {
            rawAuth
        } else if (rawAuth.isNotBlank()) {
            AwsWebSocketClient.createSignedBearerToken(rawAuth, subject = "android-orb")
        } else {
            ""
        }
        val canUseProxy = !backendHttpUrl.isNullOrBlank() && bearer.isNotBlank()
        if (token.isBlank() && !canUseProxy) {
            speakStatus("Please sign in inside Hey Chatbot to analyze your screen.")
            return
        }

        statusLabel?.text = "Observing screen to guide you..."
        ioExecutor.execute {
            val jpegBytes = captureSingleInMemoryJpeg(projection)
            if (jpegBytes == null) {
                mainHandler.post { speakStatus("Could not capture screen frame.") }
                return@execute
            }
            val guidanceQuestion = customQuestion?.takeIf { it.isNotBlank() }
                ?: "Observe what I am doing on screen and guide me step-by-step on what to do next."
            val result = ScreenGrabAnalyzer.analyzeScreenJpeg(
                jpegBytes = jpegBytes,
                question = guidanceQuestion,
                bearerOrApiKey = token.ifBlank { "proxy:render" },
                backendHttpUrl = backendHttpUrl,
                backendAuthToken = bearer,
            )
            mainHandler.post {
                statusLabel?.text = result.summary
                renderTrustedLinks(result.trustedLinks)
                if (speakOut || result.offline) {
                    ensureVoiceSpeaker().speakReply(result.summary)
                }
            }
        }
    }

    private fun renderTrustedLinks(links: List<String>) {
        val box = linksContainer ?: return
        box.removeAllViews()
        for (url in links) {
            if (!AwsWebSocketClient.isTrustedMeetingOrMailUrl(url)) continue
            val linkBtn = Button(this).apply {
                text = "Open: $url"
                setOnClickListener {
                    startActivity(
                        Intent(Intent.ACTION_VIEW, Uri.parse(url)).apply {
                            addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                        }
                    )
                }
            }
            box.addView(linkBtn)
        }
    }

    private fun captureSingleInMemoryJpeg(projection: MediaProjection): ByteArray? {
        val metrics = resources.displayMetrics
        val width = metrics.widthPixels.coerceAtLeast(720)
        val height = metrics.heightPixels.coerceAtLeast(1280)
        val density = metrics.densityDpi

        val imageReader = ImageReader.newInstance(width, height, PixelFormat.RGBA_8888, 2)
        var virtualDisplay: VirtualDisplay? = null
        return try {
            virtualDisplay = projection.createVirtualDisplay(
                "HeyChatbotScreenGrab",
                width,
                height,
                density,
                DisplayManager.VIRTUAL_DISPLAY_FLAG_AUTO_MIRROR,
                imageReader.surface,
                null,
                null,
            )
            Thread.sleep(250)
            val image = imageReader.acquireLatestImage() ?: return null
            image.use { img ->
                val plane = img.planes[0]
                val buffer = plane.buffer
                val pixelStride = plane.pixelStride
                val rowStride = plane.rowStride
                val rowPadding = rowStride - pixelStride * width
                val fullBitmap = Bitmap.createBitmap(
                    width + rowPadding / pixelStride,
                    height,
                    Bitmap.Config.ARGB_8888,
                )
                fullBitmap.copyPixelsFromBuffer(buffer)
                val cropped = Bitmap.createBitmap(fullBitmap, 0, 0, width, height)
                val scaled = Bitmap.createScaledBitmap(cropped, 1024, 576, true)
                val baos = ByteArrayOutputStream()
                scaled.compress(Bitmap.CompressFormat.JPEG, 65, baos)
                fullBitmap.recycle()
                cropped.recycle()
                scaled.recycle()
                baos.toByteArray()
            }
        } catch (_: Exception) {
            null
        } finally {
            virtualDisplay?.release()
            imageReader.close()
        }
    }

    override fun onDestroy() {
        isRunning = false
        voiceCallManager?.destroy()
        rootOverlayView?.let { runCatching { windowManager.removeView(it) } }
        mediaProjection?.stop()
        ioExecutor.shutdownNow()
        super.onDestroy()
    }

    companion object {
        @Volatile
        var isRunning: Boolean = false
            private set
        const val ACTION_STOP = "com.heychatbot.mobile.OVERLAY_STOP"
        const val EXTRA_PROJECTION_RESULT_CODE = "extra_proj_result_code"
        const val EXTRA_PROJECTION_DATA = "extra_proj_data"
        const val EXTRA_GEMINI_TOKEN = "extra_gemini_token"
        const val EXTRA_BACKEND_URL = "extra_backend_url"
        const val EXTRA_BACKEND_AUTH_TOKEN = "extra_backend_auth_token"
        private const val CHANNEL_ID = "heychatbot_floating_orb"
        private const val NOTIFICATION_ID = 4201
    }
}
