package com.heychatbot.mobile

import android.Manifest
import android.annotation.SuppressLint
import android.app.Activity
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.media.projection.MediaProjectionManager
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.PowerManager
import android.provider.Settings
import androidx.activity.ComponentActivity
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.AccountCircle
import androidx.compose.material.icons.filled.Home
import androidx.compose.material.icons.filled.Info
import androidx.compose.material.icons.filled.Lock
import androidx.compose.material.icons.filled.Menu
import androidx.compose.material.icons.filled.Notifications
import androidx.compose.material.icons.filled.PlayArrow
import androidx.compose.material.icons.filled.Search
import androidx.compose.material.icons.filled.Settings
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.DrawerValue
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.FilterChip
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalDrawerSheet
import androidx.compose.material3.ModalNavigationDrawer
import androidx.compose.material3.NavigationBar
import androidx.compose.material3.NavigationBarItem
import androidx.compose.material3.NavigationDrawerItem
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.RadioButton
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Surface
import androidx.compose.material3.Switch
import androidx.compose.material3.Tab
import androidx.compose.material3.TabRow
import androidx.compose.material3.Text
import androidx.compose.material3.TopAppBar
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.rememberDrawerState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.core.content.ContextCompat
import com.heychatbot.mobile.alarms.MeetingAlarmScheduler
import com.heychatbot.mobile.network.AssistantAction
import com.heychatbot.mobile.network.AssistantChatResponse
import com.heychatbot.mobile.network.AwsWebSocketClient
import com.heychatbot.mobile.network.CalendarMeeting
import com.heychatbot.mobile.network.TriageAlert
import com.heychatbot.mobile.overlay.FloatingAssistantService
import com.heychatbot.mobile.overlay.ScreenGrabAnalyzer
import com.heychatbot.mobile.security.AuthRepository
import com.heychatbot.mobile.security.MobileUserSession
import com.heychatbot.mobile.security.SecureVault
import com.heychatbot.mobile.security.UserAlarmPreferences
import com.heychatbot.mobile.storage.AppTriggersStore
import com.heychatbot.mobile.storage.DiscussionsStore
import com.heychatbot.mobile.storage.InstalledAppInfo
import com.heychatbot.mobile.storage.LocalTrigger
import com.heychatbot.mobile.ui.ChartsAndDiscussionsTab
import com.heychatbot.mobile.voice.VoiceCallManager
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.io.File
import java.io.FileOutputStream

private val THEME_PALETTE = listOf(
    "Emerald" to "#10B981",
    "Ocean" to "#38BDF8",
    "Violet" to "#A855F7",
    "Amber" to "#F59E0B",
    "Rose" to "#F43F5E",
)

private fun parseAccentColor(hex: String): Color {
    val clean = hex.trim().removePrefix("#")
    if (clean.length != 6) return Color(0xFF10B981)
    return runCatching {
        Color(clean.toLong(16) or 0xFF000000L)
    }.getOrDefault(Color(0xFF10B981))
}

class MainActivity : ComponentActivity() {

    private lateinit var vault: SecureVault
    private lateinit var authRepo: AuthRepository
    private var wsClient: AwsWebSocketClient? = null
    private var latestEphemeralToken: String? = null
    private var projectionResultCode: Int = Activity.RESULT_CANCELED
    private var projectionDataIntent: Intent? = null
    private val pendingGoogleCallbackCode = mutableStateOf<String?>(null)
    private val pendingGoogleCallbackError = mutableStateOf<String?>(null)

    private fun handleAuthCallbackIntent(incoming: Intent?) {
        val data = incoming?.data ?: return
        if (data.scheme == "heychatbot" && data.host == "auth-callback") {
            val code = data.getQueryParameter("code")?.trim()
            val err = data.getQueryParameter("error")?.trim()
            if (!code.isNullOrBlank()) {
                pendingGoogleCallbackError.value = null
                pendingGoogleCallbackCode.value = code
            } else if (!err.isNullOrBlank()) {
                pendingGoogleCallbackError.value = err
            }
        }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        handleAuthCallbackIntent(intent)
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        enableEdgeToEdge()
        super.onCreate(savedInstanceState)
        vault = SecureVault(this)
        authRepo = AuthRepository(vault)
        handleAuthCallbackIntent(intent)

        setContent {
            val googleCode by pendingGoogleCallbackCode
            val googleErr by pendingGoogleCallbackError
            HeyChatbotMobileRoot(
                vault = vault,
                authRepo = authRepo,
                googleCallbackCode = googleCode,
                googleCallbackError = googleErr,
                onConsumeGoogleCallback = {
                    pendingGoogleCallbackCode.value = null
                    pendingGoogleCallbackError.value = null
                },
                onLaunchExternalBrowser = { url ->
                    startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(url)))
                },
                onLaunchTrustedUrl = { url -> openTrustedUrl(url) },
                onConnectRequested = { url, token, onStatus, onAlert, onMeetings, onAiReply ->
                    wsClient?.disconnect()
                    wsClient = AwsWebSocketClient(
                        onStatusChange = { status -> runOnUiThread { onStatus(status) } },
                        onTriageAlert = { alert -> runOnUiThread { onAlert(alert) } },
                        onCalendarSync = { meetings ->
                            MeetingAlarmScheduler.scheduleMeetings(applicationContext, meetings)
                            runOnUiThread { onMeetings(meetings) }
                        },
                        onEphemeralGeminiToken = { ephemToken ->
                            latestEphemeralToken = ephemToken
                        },
                        onAiReply = { reply -> runOnUiThread { onAiReply(reply) } },
                    )
                    wsClient?.connect(url, token)
                    wsClient?.requestEphemeralGeminiToken()
                },
                onDisconnectRequested = { wsClient?.disconnect() },
                onScreenProjectionGranted = { code, data ->
                    projectionResultCode = code
                    projectionDataIntent = data
                },
                onStartFloatingOrb = { startFloatingOrbService() },
                onStopFloatingOrb = {
                    stopService(Intent(this, FloatingAssistantService::class.java))
                },
            )
        }
    }

    private fun startFloatingOrbService() {
        val intent = Intent(this, FloatingAssistantService::class.java).apply {
            putExtra(FloatingAssistantService.EXTRA_PROJECTION_RESULT_CODE, projectionResultCode)
            projectionDataIntent?.let { putExtra(FloatingAssistantService.EXTRA_PROJECTION_DATA, it) }
            latestEphemeralToken?.let { putExtra(FloatingAssistantService.EXTRA_GEMINI_TOKEN, it) }
            vault.getHttpApiUrl()?.let { putExtra(FloatingAssistantService.EXTRA_BACKEND_URL, it) }
            (vault.getSessionToken() ?: vault.getWsAuthToken())?.let {
                putExtra(FloatingAssistantService.EXTRA_BACKEND_AUTH_TOKEN, it)
            }
        }
        ContextCompat.startForegroundService(this, intent)
    }

    override fun onDestroy() {
        wsClient?.disconnect()
        super.onDestroy()
    }

    private fun openTrustedUrl(url: String) {
        if (!AwsWebSocketClient.isTrustedMeetingOrMailUrl(url)) return
        startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(url)))
    }
}

@Composable
private fun HeyChatbotMobileRoot(
    vault: SecureVault,
    authRepo: AuthRepository,
    googleCallbackCode: String?,
    googleCallbackError: String?,
    onConsumeGoogleCallback: () -> Unit,
    onLaunchExternalBrowser: (String) -> Unit,
    onLaunchTrustedUrl: (String) -> Unit,
    onConnectRequested: (
        wsUrl: String,
        token: String,
        onStatus: (String) -> Unit,
        onAlert: (TriageAlert) -> Unit,
        onMeetings: (List<CalendarMeeting>) -> Unit,
        onAiReply: (AssistantChatResponse) -> Unit,
    ) -> Unit,
    onDisconnectRequested: () -> Unit,
    onScreenProjectionGranted: (Int, Intent?) -> Unit,
    onStartFloatingOrb: () -> Unit,
    onStopFloatingOrb: () -> Unit,
) {
    var session by remember { mutableStateOf(authRepo.currentSession()) }
    var prefs by remember { mutableStateOf(vault.getPreferences()) }
    val primaryAccent = parseAccentColor(prefs.accentColorHex)

    MaterialTheme(
        colorScheme = darkColorScheme(
            primary = primaryAccent,
            secondary = Color(0xFF38BDF8),
            background = Color(0xFF070B14),
            surface = Color(0xFF0F172A),
            surfaceVariant = Color(0xFF162033),
        )
    ) {
        Surface(modifier = Modifier.fillMaxSize(), color = MaterialTheme.colorScheme.background) {
            if (session == null) {
                AuthGateScreen(
                    vault = vault,
                    authRepo = authRepo,
                    googleCallbackCode = googleCallbackCode,
                    googleCallbackError = googleCallbackError,
                    onConsumeGoogleCallback = onConsumeGoogleCallback,
                    onLaunchExternalBrowser = onLaunchExternalBrowser,
                    onAuthenticated = { newSession -> session = newSession },
                )
            } else {
                AuthenticatedDrawerWorkspace(
                    session = session!!,
                    prefs = prefs,
                    primaryAccent = primaryAccent,
                    vault = vault,
                    authRepo = authRepo,
                    onPreferencesChanged = { updated ->
                        prefs = updated
                        vault.savePreferences(updated)
                    },
                    onSessionUpdated = { updated -> session = updated },
                    onLoggedOut = {
                        onDisconnectRequested()
                        onStopFloatingOrb()
                        authRepo.logout()
                        session = null
                    },
                    onLaunchTrustedUrl = onLaunchTrustedUrl,
                    onConnectRequested = onConnectRequested,
                    onDisconnectRequested = onDisconnectRequested,
                    onScreenProjectionGranted = onScreenProjectionGranted,
                    onStartFloatingOrb = onStartFloatingOrb,
                    onStopFloatingOrb = onStopFloatingOrb,
                )
            }
        }
    }
}

@Composable
private fun AuthGateScreen(
    vault: SecureVault,
    authRepo: AuthRepository,
    googleCallbackCode: String?,
    googleCallbackError: String?,
    onConsumeGoogleCallback: () -> Unit,
    onLaunchExternalBrowser: (String) -> Unit,
    onAuthenticated: (MobileUserSession) -> Unit,
) {
    val scope = rememberCoroutineScope()
    var authTab by remember { mutableIntStateOf(0) }
    var userId by remember { mutableStateOf("") }
    var email by remember { mutableStateOf("") }
    var password by remember { mutableStateOf("") }
    var resetCode by remember { mutableStateOf("") }
    var errorMsg by remember { mutableStateOf<String?>(null) }
    var infoMsg by remember { mutableStateOf<String?>(null) }
    var googleBusy by remember { mutableStateOf(false) }

    LaunchedEffect(googleCallbackCode, googleCallbackError) {
        if (!googleCallbackError.isNullOrBlank()) {
            errorMsg = googleCallbackError
            infoMsg = null
            googleBusy = false
            onConsumeGoogleCallback()
        } else if (!googleCallbackCode.isNullOrBlank()) {
            val code = googleCallbackCode
            googleBusy = true
            infoMsg = "Verifying Google sign-in with Render..."
            errorMsg = null
            val res = withContext(Dispatchers.IO) { authRepo.exchangeGoogleCode(code) }
            onConsumeGoogleCallback()
            googleBusy = false
            res.onSuccess {
                infoMsg = null
                onAuthenticated(it)
            }.onFailure { err ->
                infoMsg = null
                errorMsg = err.message ?: "Google authentication failed."
            }
        }
    }

    Box(
        modifier = Modifier
            .fillMaxSize()
            .statusBarsPadding()
            .navigationBarsPadding()
            .imePadding(),
        contentAlignment = Alignment.TopCenter,
    ) {
        LazyColumn(
            modifier = Modifier
                .widthIn(max = 460.dp)
                .fillMaxSize()
                .padding(horizontal = 20.dp),
            horizontalAlignment = Alignment.CenterHorizontally,
            verticalArrangement = Arrangement.spacedBy(12.dp),
            contentPadding = PaddingValues(vertical = 20.dp),
        ) {
            item {
                Spacer(modifier = Modifier.height(8.dp))
                Image(
                    painter = painterResource(id = R.drawable.ic_hey_chatbot_logo),
                    contentDescription = "Hey Chatbot Logo",
                    modifier = Modifier.size(80.dp),
                )
                Spacer(modifier = Modifier.height(8.dp))
                Text("Hey Chatbot", style = MaterialTheme.typography.headlineMedium, fontWeight = FontWeight.Bold)
                Text(
                    "Sign in to access your AI Co-Pilot, Alarms & Email Triage",
                    style = MaterialTheme.typography.bodySmall,
                    color = Color(0xFF94A3B8),
                )
            }

            item {
                TabRow(selectedTabIndex = authTab, containerColor = Color(0xFF0F172A)) {
                    listOf("Sign In", "Sign Up", "Reset").forEachIndexed { idx, label ->
                        Tab(
                            selected = authTab == idx,
                            onClick = {
                                authTab = idx
                                errorMsg = null
                                infoMsg = null
                            },
                            text = { Text(label, maxLines = 1, overflow = TextOverflow.Ellipsis) },
                        )
                    }
                }
            }

        if (errorMsg != null) {
            item {
                Card(colors = CardDefaults.cardColors(containerColor = Color(0xFF7F1D1D))) {
                    Text(errorMsg!!, modifier = Modifier.padding(12.dp), color = Color.White)
                }
            }
        }
        if (infoMsg != null) {
            item {
                Card(colors = CardDefaults.cardColors(containerColor = Color(0xFF064E3B))) {
                    Text(infoMsg!!, modifier = Modifier.padding(12.dp), color = Color.White)
                }
            }
        }

        item {
            Card(
                modifier = Modifier.fillMaxWidth(),
                shape = RoundedCornerShape(18.dp),
                colors = CardDefaults.cardColors(containerColor = Color(0xFF0F172A)),
                border = BorderStroke(1.dp, Color(0xFF263449)),
            ) {
                Column(
                    modifier = Modifier.padding(18.dp),
                    verticalArrangement = Arrangement.spacedBy(10.dp),
                ) {
                    when (authTab) {
                        0 -> {
                            OutlinedTextField(
                                value = email,
                                onValueChange = { email = it },
                                label = { Text("Email ID or User ID") },
                                modifier = Modifier.fillMaxWidth(),
                            )
                            OutlinedTextField(
                                value = password,
                                onValueChange = { password = it },
                                label = { Text("Password") },
                                visualTransformation = PasswordVisualTransformation(),
                                modifier = Modifier.fillMaxWidth(),
                            )
                            Button(
                                onClick = {
                                    scope.launch {
                                        val res = withContext(Dispatchers.IO) { authRepo.login(email, password) }
                                        res.onSuccess(onAuthenticated).onFailure { errorMsg = it.message }
                                    }
                                },
                                modifier = Modifier.fillMaxWidth(),
                                shape = RoundedCornerShape(12.dp),
                            ) { Text("Sign In", fontWeight = FontWeight.Bold) }
                        }

                        1 -> {
                            OutlinedTextField(
                                value = userId,
                                onValueChange = { userId = it },
                                label = { Text("User ID (3-32 chars)") },
                                modifier = Modifier.fillMaxWidth(),
                            )
                            OutlinedTextField(
                                value = email,
                                onValueChange = { email = it },
                                label = { Text("Email ID") },
                                modifier = Modifier.fillMaxWidth(),
                            )
                            OutlinedTextField(
                                value = password,
                                onValueChange = { password = it },
                                label = { Text("Password (min 8 chars)") },
                                visualTransformation = PasswordVisualTransformation(),
                                modifier = Modifier.fillMaxWidth(),
                            )
                            Button(
                                onClick = {
                                    scope.launch {
                                        val res = withContext(Dispatchers.IO) {
                                            authRepo.signup(userId, email, password)
                                        }
                                        res.onSuccess(onAuthenticated).onFailure { errorMsg = it.message }
                                    }
                                },
                                modifier = Modifier.fillMaxWidth(),
                                shape = RoundedCornerShape(12.dp),
                            ) { Text("Create Account", fontWeight = FontWeight.Bold) }
                        }

                        2 -> {
                            OutlinedTextField(
                                value = email,
                                onValueChange = { email = it },
                                label = { Text("Registered Email ID") },
                                modifier = Modifier.fillMaxWidth(),
                            )
                            OutlinedButton(
                                onClick = {
                                    scope.launch {
                                        val res = withContext(Dispatchers.IO) {
                                            authRepo.requestPasswordReset(email)
                                        }
                                        res.onSuccess { localCode ->
                                            infoMsg = if (localCode != null) {
                                                "Reset code (15m): $localCode"
                                            } else {
                                                "Reset code requested on backend."
                                            }
                                            errorMsg = null
                                        }.onFailure { errorMsg = it.message }
                                    }
                                },
                                modifier = Modifier.fillMaxWidth(),
                            ) { Text("Send Reset Code") }
                            OutlinedTextField(
                                value = resetCode,
                                onValueChange = { resetCode = it },
                                label = { Text("6-Digit Reset Code") },
                                modifier = Modifier.fillMaxWidth(),
                            )
                            OutlinedTextField(
                                value = password,
                                onValueChange = { password = it },
                                label = { Text("New Password (min 8 chars)") },
                                visualTransformation = PasswordVisualTransformation(),
                                modifier = Modifier.fillMaxWidth(),
                            )
                            Button(
                                onClick = {
                                    scope.launch {
                                        val res = withContext(Dispatchers.IO) {
                                            authRepo.confirmPasswordReset(email, resetCode, password)
                                        }
                                        res.onSuccess {
                                            infoMsg = "Password updated. You can now Sign In."
                                            errorMsg = null
                                            authTab = 0
                                        }.onFailure { errorMsg = it.message }
                                    }
                                },
                                modifier = Modifier.fillMaxWidth(),
                                shape = RoundedCornerShape(12.dp),
                            ) { Text("Reset Password", fontWeight = FontWeight.Bold) }
                        }
                    }

                    HorizontalDivider(modifier = Modifier.padding(vertical = 4.dp))
                    Button(
                        enabled = !googleBusy,
                        onClick = {
                            googleBusy = true
                            errorMsg = null
                            infoMsg = "Opening Google Sign-In..."
                            scope.launch {
                                val res = withContext(Dispatchers.IO) { authRepo.buildGoogleOAuthStartUrl() }
                                res.onSuccess { startUrl ->
                                    googleBusy = false
                                    onLaunchExternalBrowser(startUrl)
                                }.onFailure { err ->
                                    googleBusy = false
                                    infoMsg = null
                                    errorMsg = err.message ?: "Could not start Google Sign-In"
                                }
                            }
                        },
                        colors = ButtonDefaults.buttonColors(
                            containerColor = Color.White,
                            contentColor = Color(0xFF0F172A),
                        ),
                        shape = RoundedCornerShape(12.dp),
                        modifier = Modifier.fillMaxWidth(),
                    ) {
                        Text(
                            if (googleBusy) "Connecting to Google..." else "G   Continue with Google",
                            fontWeight = FontWeight.Bold,
                        )
                    }
                }
            }
        }
    }
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@SuppressLint("BatteryLife")
@Composable
private fun AuthenticatedDrawerWorkspace(
    session: MobileUserSession,
    prefs: UserAlarmPreferences,
    primaryAccent: Color,
    vault: SecureVault,
    authRepo: AuthRepository,
    onPreferencesChanged: (UserAlarmPreferences) -> Unit,
    onSessionUpdated: (MobileUserSession) -> Unit,
    onLoggedOut: () -> Unit,
    onLaunchTrustedUrl: (String) -> Unit,
    onConnectRequested: (
        wsUrl: String,
        token: String,
        onStatus: (String) -> Unit,
        onAlert: (TriageAlert) -> Unit,
        onMeetings: (List<CalendarMeeting>) -> Unit,
        onAiReply: (AssistantChatResponse) -> Unit,
    ) -> Unit,
    onDisconnectRequested: () -> Unit,
    onScreenProjectionGranted: (Int, Intent?) -> Unit,
    onStartFloatingOrb: () -> Unit,
    onStopFloatingOrb: () -> Unit,
) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    val drawerState = rememberDrawerState(DrawerValue.Closed)
    var selectedSection by remember { mutableIntStateOf(0) }
    var status by remember { mutableStateOf("Idle") }
    var emergencyMuted by remember { mutableStateOf(false) }
    var avatarPath by remember(session.userId) { mutableStateOf(vault.getAvatarPath(session.userId)) }

    var micGranted by remember {
        mutableStateOf(
            ContextCompat.checkSelfPermission(context, Manifest.permission.RECORD_AUDIO) ==
                PackageManager.PERMISSION_GRANTED
        )
    }
    var notifGranted by remember {
        mutableStateOf(
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                ContextCompat.checkSelfPermission(context, Manifest.permission.POST_NOTIFICATIONS) ==
                    PackageManager.PERMISSION_GRANTED
            } else {
                true
            }
        )
    }
    var exactAlarmGranted by remember {
        mutableStateOf(MeetingAlarmScheduler.canScheduleExactAlarms(context))
    }
    var overlayGranted by remember { mutableStateOf(Settings.canDrawOverlays(context)) }
    var batteryUnrestricted by remember { mutableStateOf(isIgnoringBatteryOptimizations(context)) }
    var screenGrabGranted by remember { mutableStateOf(false) }
    var callState by remember { mutableStateOf("Idle") }
    var pendingCallAfterMic by remember { mutableStateOf(false) }

    val alerts = remember { mutableStateListOf<TriageAlert>() }
    val meetings = remember { mutableStateListOf<CalendarMeeting>() }
    val discussionsStore = remember(context) { DiscussionsStore(context) }
    val triggersStore = remember(context) { AppTriggersStore(context) }
    val savedTriggers = remember(session.userId) {
        mutableStateListOf<LocalTrigger>().apply {
            addAll(triggersStore.listTriggers(session.userId))
        }
    }
    var showAddTriggerPopup by remember { mutableStateOf(false) }
    val chatFeed = remember(session.userId) {
        val list = mutableStateListOf<ChatEntry>()
        val existingThread = discussionsStore.getOrCreateChatThread(session.userId)
        if (existingThread.messages.isEmpty()) {
            list.add(
                ChatEntry(
                    isUser = false,
                    text = "Hi ${session.displayName}! Say or type 'Hey Chatbot' anytime. Conversations, staff notes, and triggers save 100% locally on your device.",
                    actions = listOf(
                        AssistantAction("schedule_test_alarm", "Test Wakeup Alarm", "5"),
                        AssistantAction("open_url", "Open Google Meet", "https://meet.google.com"),
                    ),
                )
            )
        } else {
            existingThread.messages.takeLast(30).forEach { msg ->
                list.add(ChatEntry(isUser = msg.role == "user", text = msg.text))
            }
        }
        list
    }
    var assistantBusy by remember { mutableStateOf(false) }

    fun classifyLocalCategory(text: String): String {
        val lower = text.lowercase()
        return when {
            listOf("intern", "placement", "interview", "shortlist", "resume").any { it in lower } -> "INTERNSHIP_URGENT"
            listOf("meet", "zoom", "teams", "calendar", "alarm", "remind", "schedule").any { it in lower } -> "MEETING_INVITE"
            listOf("leetcode", "codeforces", "algorithm", "coding", "dsa", "dp", "graph").any { it in lower } -> "CODING_MENTOR"
            listOf("staff", "professor", "faculty", "assignment", "exam", "class", "lecture", "deadline", "submission").any { it in lower } -> "ACADEMIC"
            else -> "GENERAL"
        }
    }

    fun persistChatAndCreateLocalTrigger(
        prompt: String,
        reply: String,
        actions: List<AssistantAction>,
    ): String? {
        val chatThread = discussionsStore.getOrCreateChatThread(session.userId)
        discussionsStore.appendMessage(chatThread.discussionId, "user", prompt)
        discussionsStore.appendMessage(chatThread.discussionId, "assistant", reply)

        val lower = prompt.lowercase()
        val hasTriggerIntent = actions.any { it.type == "save_discussion" } ||
            listOf("save", "store", "remember", "note", "staff", "track", "monitor", "assignment", "deadline", "internship", "remind")
                .any { it in lower }
        if (!hasTriggerIntent) return null

        val cat = classifyLocalCategory(prompt)
        val cleanTitle = prompt
            .replace(Regex("(?i)^(?:hey\\s+chatbot[,:\\s]*|save|store|remember|note|track|monitor)\\s*"), "")
            .trim()
            .ifBlank { "Monitored Update" }
            .take(64)
        val rec = discussionsStore.createDiscussion(
            userId = session.userId,
            title = cleanTitle,
            category = cat,
            initialMessage = "Saved locally from chat:\nUser: $prompt\nHey Chatbot: $reply",
        )
        return rec.title
    }

    val settingsRefreshLauncher = rememberLauncherForActivityResult(
        ActivityResultContracts.StartActivityForResult()
    ) {
        exactAlarmGranted = MeetingAlarmScheduler.canScheduleExactAlarms(context)
        overlayGranted = Settings.canDrawOverlays(context)
        batteryUnrestricted = isIgnoringBatteryOptimizations(context)
    }

    var voiceCallRef by remember { mutableStateOf<VoiceCallManager?>(null) }
    val latestPrefs by rememberUpdatedState(prefs)

    fun isPureWakeQuery(raw: String): Boolean {
        if (raw == VoiceCallManager.WAKE_ONLY_SIGNAL) return true
        val norm = raw.lowercase().replace(Regex("[^a-z0-9\\s]"), " ").replace(Regex("\\s+"), " ").trim()
        val customNorm = latestPrefs.customWakePhrase.lowercase().replace(Regex("[^a-z0-9\\s]"), " ").replace(Regex("\\s+"), " ").trim()
        return norm == customNorm || norm == "hey chatbot" || norm == "hey chat bot"
    }

    fun executeAssistantAction(act: AssistantAction) {
        when (act.type) {
            "open_url" -> onLaunchTrustedUrl(act.target)
            "schedule_test_alarm" -> MeetingAlarmScheduler.scheduleTestAlarm(context, 5)
            "save_discussion" -> {
                val content = act.target.trim().ifBlank { "Saved from Hey Chatbot" }
                discussionsStore.createDiscussion(
                    userId = session.userId,
                    title = content.take(64),
                    category = classifyLocalCategory(content),
                    initialMessage = content,
                )
            }
            "start_orb" -> if (overlayGranted) {
                onStartFloatingOrb()
            } else {
                settingsRefreshLauncher.launch(
                    Intent(Settings.ACTION_MANAGE_OVERLAY_PERMISSION).apply {
                        data = Uri.parse("package:${context.packageName}")
                    }
                )
            }
            "stop_orb" -> onStopFloatingOrb()
            "open_tab" -> selectedSection = when (act.target) {
                "charts" -> 2
                "alarms" -> 3
                "profile" -> 4
                else -> 1
            }
            "run_trigger" -> {
                val matched = savedTriggers.firstOrNull { it.triggerId == act.target }
                if (matched != null) {
                    triggersStore.executeTrigger(matched) { msg -> voiceCallRef?.speakReply(msg) }
                }
            }
        }
    }

    fun askServerAssistant(rawPrompt: String, speakResponse: Boolean = false) {
        val trimmed = rawPrompt.trim()
        if (trimmed.isBlank() || assistantBusy) return
        if (isPureWakeQuery(trimmed)) {
            val displayPrompt = if (trimmed == VoiceCallManager.WAKE_ONLY_SIGNAL) latestPrefs.customWakePhrase else trimmed
            val wakeReply = latestPrefs.customWakeReply.ifBlank { SecureVault.DEFAULT_WAKE_REPLY }
            chatFeed.add(ChatEntry(isUser = true, text = displayPrompt))
            chatFeed.add(
                ChatEntry(
                    isUser = false,
                    text = wakeReply,
                    actions = listOf(
                        AssistantAction("save_discussion", "Save Note Locally", ""),
                        AssistantAction("schedule_test_alarm", "Ring Wakeup Alarm (5s)", "5"),
                        AssistantAction("start_orb", "Start Floating Sound Orb", ""),
                    ),
                )
            )
            if (speakResponse || voiceCallRef?.isCallActive == true) {
                voiceCallRef?.speakReply(wakeReply, openSingleTurnAfterSpeak = true)
            }
            return
        }
        val prompt = trimmed
        chatFeed.add(ChatEntry(isUser = true, text = prompt))
        assistantBusy = true
        scope.launch {
            val localMatch = withContext(Dispatchers.IO) {
                triggersStore.findMatchingTrigger(session.userId, prompt)
            }
            val localCtx = withContext(Dispatchers.IO) {
                discussionsStore.buildLocalContextSummary(session.userId)
            }
            val httpBase = AwsWebSocketClient.deriveHttpBaseUrl(
                vault.getHttpApiUrl(),
            ) ?: vault.getHttpApiUrl()
            val authTok = vault.getSessionToken() ?: vault.getWsAuthToken().orEmpty()
            val result = withContext(Dispatchers.IO) {
                AwsWebSocketClient({}, {}, {}, {}).sendAiChat(httpBase, authTok, prompt, localCtx)
            }
            val replyText = if (
                result.error != null &&
                (result.reply.contains("Could not reach", ignoreCase = true) || result.reply.contains("network", ignoreCase = true))
            ) {
                ScreenGrabAnalyzer.OFFLINE_MESSAGE
            } else {
                result.reply
            }
            val triggeredTitle = withContext(Dispatchers.IO) {
                persistChatAndCreateLocalTrigger(prompt, replyText, result.actions)
            }
            assistantBusy = false
            val finalActions = buildList {
                if (localMatch != null) {
                    add(AssistantAction("run_trigger", "Run: ${localMatch.title}", localMatch.triggerId))
                }
                addAll(result.actions)
                if (triggeredTitle != null && none { it.type == "open_tab" }) {
                    add(AssistantAction("open_tab", "Saved Locally: View Charts", "charts"))
                }
            }
            chatFeed.add(
                ChatEntry(
                    isUser = false,
                    text = replyText,
                    actions = finalActions,
                )
            )
            if (speakResponse || replyText == ScreenGrabAnalyzer.OFFLINE_MESSAGE) {
                voiceCallRef?.speakReply(replyText)
            }
            if (localMatch != null && (prompt.lowercase().startsWith("open ") || prompt.lowercase().contains("trigger") || prompt.lowercase().contains("launch"))) {
                triggersStore.executeTrigger(localMatch) { msg -> voiceCallRef?.speakReply(msg) }
            }
            result.actions.firstOrNull {
                it.type in setOf("schedule_test_alarm", "start_orb", "open_tab")
            }?.let { autoAct -> executeAssistantAction(autoAct) }
        }
    }

    val voiceCall = remember {
        VoiceCallManager(
            context = context,
            onStateChanged = { state ->
                callState = state
                if (state != "Idle") status = "Call: $state" else if (!emergencyMuted) status = "Idle"
            },
            onSpokenQuery = { spoken ->
                selectedSection = 1
                askServerAssistant(spoken, speakResponse = true)
            },
            wakePhraseProvider = { latestPrefs.customWakePhrase },
        )
    }
    voiceCallRef = voiceCall
    DisposableEffect(Unit) {
        onDispose { voiceCall.destroy() }
    }

    LaunchedEffect(micGranted, emergencyMuted, prefs.autoWakeListen, overlayGranted) {
        val orbOwnsWake = overlayGranted && micGranted && !emergencyMuted && prefs.autoWakeListen
        if (orbOwnsWake) {
            if (voiceCall.isCallActive && voiceCall.isWakeOnlyMode) {
                voiceCall.stopCall()
            }
        } else if (micGranted && !emergencyMuted && prefs.autoWakeListen && !voiceCall.isCallActive) {
            voiceCall.startCall(wakeOnly = true)
        } else if ((!prefs.autoWakeListen || emergencyMuted) && voiceCall.isCallActive && voiceCall.isWakeOnlyMode) {
            voiceCall.stopCall()
        }
    }

    fun toggleVoiceCall() {
        if (voiceCall.isCallActive && !voiceCall.isWakeOnlyMode) {
            if (prefs.autoWakeListen && micGranted && !emergencyMuted) {
                voiceCall.startCall(wakeOnly = true)
            } else {
                voiceCall.stopCall()
            }
            return
        }
        if (emergencyMuted) {
            callState = "Unmute Privacy Mute first"
            return
        }
        if (!micGranted) {
            pendingCallAfterMic = true
            return
        }
        voiceCall.startCall(wakeOnly = false)
    }

    val micLauncher = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
        micGranted = granted
        if (granted && pendingCallAfterMic) {
            pendingCallAfterMic = false
            voiceCall.startCall()
        }
    }
    val entryPermissionsLauncher = rememberLauncherForActivityResult(
        ActivityResultContracts.RequestMultiplePermissions()
    ) { results ->
        results[Manifest.permission.RECORD_AUDIO]?.let { micGranted = it }
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            results[Manifest.permission.POST_NOTIFICATIONS]?.let { notifGranted = it }
        }
    }

    LaunchedEffect(overlayGranted, micGranted, screenGrabGranted, emergencyMuted) {
        if (overlayGranted && !emergencyMuted && (micGranted || screenGrabGranted)) {
            onStartFloatingOrb()
        }
    }

    LaunchedEffect(session.userId) {
        val valid = withContext(Dispatchers.IO) { authRepo.verifySessionWithServer() }
        if (!valid) {
            onLoggedOut()
            return@LaunchedEffect
        }
        if (!vault.hasPromptedLaunchPermissions()) {
            vault.markLaunchPermissionsPrompted()
            val toRequest = mutableListOf<String>()
            if (!micGranted) toRequest.add(Manifest.permission.RECORD_AUDIO)
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU && !notifGranted) {
                toRequest.add(Manifest.permission.POST_NOTIFICATIONS)
            }
            if (toRequest.isNotEmpty()) {
                entryPermissionsLauncher.launch(toRequest.toTypedArray())
            }
        }
    }
    val screenCaptureLauncher = rememberLauncherForActivityResult(
        ActivityResultContracts.StartActivityForResult()
    ) { res ->
        val granted = res.resultCode == Activity.RESULT_OK && res.data != null
        screenGrabGranted = granted
        if (granted) onScreenProjectionGranted(res.resultCode, res.data)
    }
    val avatarPickerLauncher = rememberLauncherForActivityResult(
        ActivityResultContracts.GetContent()
    ) { uri ->
        if (uri != null) {
            val savedPath = saveAvatarToInternalStorage(context, session.userId, uri)
            if (savedPath != null) {
                vault.saveAvatarPath(session.userId, savedPath)
                avatarPath = savedPath
            }
        }
    }

    ModalNavigationDrawer(
        drawerState = drawerState,
        drawerContent = {
            ModalDrawerSheet(drawerContainerColor = Color(0xFF0F172A)) {
                Column(
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(18.dp),
                    verticalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Image(
                            painter = painterResource(id = R.drawable.ic_hey_chatbot_logo),
                            contentDescription = "Hey Chatbot Logo",
                            modifier = Modifier.size(36.dp),
                        )
                        Spacer(modifier = Modifier.width(10.dp))
                        Text("Hey Chatbot", style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold)
                    }

                    Card(
                        shape = RoundedCornerShape(14.dp),
                        colors = CardDefaults.cardColors(containerColor = Color(0xFF162033)),
                        border = BorderStroke(1.dp, Color(0xFF263449)),
                    ) {
                        Row(
                            modifier = Modifier.fillMaxWidth().padding(12.dp),
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            CircularUserAvatar(
                                avatarPath = avatarPath,
                                displayName = session.displayName,
                                accentColor = primaryAccent,
                                size = 48.dp,
                            )
                            Spacer(modifier = Modifier.width(12.dp))
                            Column {
                                Text(session.displayName, fontWeight = FontWeight.Bold)
                                Text("@${session.userId}", color = primaryAccent, style = MaterialTheme.typography.bodySmall)
                                Text(session.email, color = Color(0xFF94A3B8), style = MaterialTheme.typography.labelSmall)
                            }
                        }
                    }

                    Text(
                        "Active Profile: ${prefs.activeProfile}",
                        color = Color(0xFF38BDF8),
                        style = MaterialTheme.typography.labelMedium,
                    )
                }
                HorizontalDivider()
                Spacer(modifier = Modifier.height(6.dp))

                val navItems = listOf(
                    Triple(0, "Home", Icons.Default.Home),
                    Triple(1, "AI Assistant", Icons.Default.Search),
                    Triple(2, "Charts & Discussions", Icons.Default.Info),
                    Triple(3, "Alarms & Sound Orb", Icons.Default.Notifications),
                    Triple(4, "Profile, Photo & Colors", Icons.Default.AccountCircle),
                )
                navItems.forEach { (idx, label, icon) ->
                    NavigationDrawerItem(
                        label = { Text(label) },
                        icon = { Icon(icon, contentDescription = label) },
                        selected = selectedSection == idx,
                        onClick = {
                            selectedSection = idx
                            scope.launch { drawerState.close() }
                        },
                        modifier = Modifier.padding(horizontal = 12.dp, vertical = 2.dp),
                    )
                }

                Spacer(modifier = Modifier.weight(1f))
                HorizontalDivider()
                OutlinedButton(
                    onClick = onLoggedOut,
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(16.dp),
                    shape = RoundedCornerShape(12.dp),
                ) {
                    Text("Logout (@${session.userId})")
                }
            }
        },
    ) {
        Scaffold(
            topBar = {
                TopAppBar(
                    title = {
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            Image(
                                painter = painterResource(id = R.drawable.ic_hey_chatbot_logo),
                                contentDescription = null,
                                modifier = Modifier.size(28.dp),
                            )
                            Spacer(modifier = Modifier.width(10.dp))
                            Column {
                                Text("Hey Chatbot", style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold)
                                Text(
                                    "$status • ${prefs.activeProfile}",
                                    style = MaterialTheme.typography.labelSmall,
                                    color = primaryAccent,
                                )
                            }
                        }
                    },
                    navigationIcon = {
                        IconButton(onClick = { scope.launch { drawerState.open() } }) {
                            Icon(Icons.Default.Menu, contentDescription = "Open side menu")
                        }
                    },
                    actions = {
                        Box(
                            modifier = Modifier
                                .padding(end = 12.dp)
                                .clickable { selectedSection = 4 }
                        ) {
                            CircularUserAvatar(
                                avatarPath = avatarPath,
                                displayName = session.displayName,
                                accentColor = primaryAccent,
                                size = 34.dp,
                            )
                        }
                    },
                )
            },
            bottomBar = {
                NavigationBar(
                    containerColor = Color(0xFF0F172A),
                    contentColor = Color.White,
                ) {
                    val bottomTabs = listOf(
                        Triple(0, "Home", Icons.Default.Home),
                        Triple(1, "AI", Icons.Default.Search),
                        Triple(2, "Charts", Icons.Default.Info),
                        Triple(3, "Alarms", Icons.Default.Notifications),
                    )
                    bottomTabs.forEach { (idx, label, icon) ->
                        NavigationBarItem(
                            selected = selectedSection == idx,
                            onClick = { selectedSection = idx },
                            icon = { Icon(icon, contentDescription = label) },
                            label = { Text(label, maxLines = 1, overflow = TextOverflow.Ellipsis) },
                        )
                    }
                }
            },
        ) { innerPadding ->
            Box(
                modifier = Modifier
                    .fillMaxSize()
                    .padding(innerPadding),
                contentAlignment = Alignment.TopCenter,
            ) {
            Column(
                modifier = Modifier
                    .widthIn(max = 600.dp)
                    .fillMaxSize()
                    .padding(horizontal = 16.dp, vertical = 10.dp),
            ) {
                when (selectedSection) {
                    0 -> DashboardTab(
                        vault = vault,
                        primaryAccent = primaryAccent,
                        status = status,
                        emergencyMuted = emergencyMuted,
                        meetings = meetings,
                        alerts = alerts,
                        onEmergencyMuteChanged = { muted ->
                            emergencyMuted = muted
                            if (muted) {
                                voiceCall.stopCall()
                                onDisconnectRequested()
                                onStopFloatingOrb()
                                status = "Muted (Privacy Kill Switch)"
                            } else {
                                status = "Idle"
                            }
                        },
                        onConnect = {
                            val resolvedWs = vault.getWsUrl()
                            val resolvedTok = vault.getWsAuthToken()?.takeIf { it.isNotBlank() }
                                ?: vault.getSessionToken()
                                ?: ""
                            if (!emergencyMuted && resolvedWs.isNotBlank() && resolvedTok.isNotBlank() && !resolvedTok.startsWith("local.")) {
                                onConnectRequested(
                                    resolvedWs,
                                    resolvedTok,
                                    { status = it },
                                    { alerts.add(0, it) },
                                    { list ->
                                        meetings.clear()
                                        meetings.addAll(list)
                                    },
                                    { reply ->
                                        chatFeed.add(
                                            ChatEntry(
                                                isUser = false,
                                                text = reply.reply,
                                                actions = reply.actions,
                                            )
                                        )
                                    },
                                )
                            } else {
                                status = "Sign in required for cloud sync"
                            }
                        },
                        onDisconnect = onDisconnectRequested,
                        callState = callState,
                        isCalling = voiceCall.isCallActive,
                        onToggleCall = {
                            if (!micGranted && !voiceCall.isCallActive) {
                                pendingCallAfterMic = true
                                micLauncher.launch(Manifest.permission.RECORD_AUDIO)
                            } else {
                                toggleVoiceCall()
                            }
                        },
                        onOpenAssistant = { selectedSection = 1 },
                        onQuickAsk = { q ->
                            selectedSection = 1
                            askServerAssistant(q)
                        },
                        onLaunchTrustedUrl = onLaunchTrustedUrl,
                        triggers = savedTriggers,
                        onOpenAddTrigger = { showAddTriggerPopup = true },
                        onRunTrigger = { trig ->
                            triggersStore.executeTrigger(trig) { msg -> voiceCallRef?.speakReply(msg) }
                        },
                        onDeleteTrigger = { trigId ->
                            triggersStore.deleteTrigger(session.userId, trigId)
                            savedTriggers.clear()
                            savedTriggers.addAll(triggersStore.listTriggers(session.userId))
                        },
                    )

                    1 -> AssistantTab(
                        primaryAccent = primaryAccent,
                        wakePhrase = prefs.customWakePhrase,
                        chatFeed = chatFeed,
                        busy = assistantBusy,
                        callState = callState,
                        isCalling = voiceCall.isCallActive && !voiceCall.isWakeOnlyMode,
                        onToggleCall = {
                            if (!micGranted && !voiceCall.isCallActive) {
                                pendingCallAfterMic = true
                                micLauncher.launch(Manifest.permission.RECORD_AUDIO)
                            } else {
                                toggleVoiceCall()
                            }
                        },
                        onCustomizeWake = { selectedSection = 4 },
                        onSendPrompt = { q -> askServerAssistant(q, speakResponse = true) },
                        onExecuteAction = ::executeAssistantAction,
                    )

                    2 -> ChartsAndDiscussionsTab(
                        userId = session.userId,
                        store = discussionsStore,
                        primaryAccent = primaryAccent,
                        syncedMeetingsCount = meetings.size,
                    )

                    3 -> ProfilesAndAlarmsTab(
                        prefs = prefs,
                        primaryAccent = primaryAccent,
                        overlayGranted = overlayGranted,
                        exactAlarmGranted = exactAlarmGranted,
                        onUpdatePrefs = onPreferencesChanged,
                        onRequestExactAlarm = {
                            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
                                settingsRefreshLauncher.launch(
                                    Intent(Settings.ACTION_REQUEST_SCHEDULE_EXACT_ALARM).apply {
                                        data = Uri.parse("package:${context.packageName}")
                                    }
                                )
                            }
                        },
                        onRequestOverlay = {
                            settingsRefreshLauncher.launch(
                                Intent(Settings.ACTION_MANAGE_OVERLAY_PERMISSION).apply {
                                    data = Uri.parse("package:${context.packageName}")
                                }
                            )
                        },
                        onTestAlarm = { MeetingAlarmScheduler.scheduleTestAlarm(context, 5) },
                        onStartFloatingOrb = onStartFloatingOrb,
                        onStopFloatingOrb = onStopFloatingOrb,
                    )

                    4 -> ProfileCustomizeTab(
                        session = session,
                        prefs = prefs,
                        avatarPath = avatarPath,
                        primaryAccent = primaryAccent,
                        authRepo = authRepo,
                        onPickAvatar = { avatarPickerLauncher.launch("image/*") },
                        onTestWakeReply = { replyText -> voiceCallRef?.speakReply(replyText) },
                        onProfileSaved = { newSession, newPrefs ->
                            onPreferencesChanged(newPrefs)
                            onSessionUpdated(newSession)
                        },
                        onLoggedOut = onLoggedOut,
                    )
                }
            }
            }
        }
    }

    if (showAddTriggerPopup) {
        AddTriggerPopupDialog(
            userId = session.userId,
            primaryAccent = primaryAccent,
            triggersStore = triggersStore,
            onDismiss = { showAddTriggerPopup = false },
            onSaved = {
                savedTriggers.clear()
                savedTriggers.addAll(triggersStore.listTriggers(session.userId))
                showAddTriggerPopup = false
            },
        )
    }
}

@Composable
private fun CircularUserAvatar(
    avatarPath: String?,
    displayName: String,
    accentColor: Color,
    size: Dp,
) {
    val bmp: ImageBitmap? = remember(avatarPath) {
        if (!avatarPath.isNullOrBlank() && File(avatarPath).isFile) {
            BitmapFactory.decodeFile(avatarPath)?.asImageBitmap()
        } else {
            null
        }
    }

    Box(
        modifier = Modifier
            .size(size)
            .clip(CircleShape)
            .background(Color(0xFF1E293B))
            .border(2.dp, accentColor, CircleShape),
        contentAlignment = Alignment.Center,
    ) {
        if (bmp != null) {
            Image(
                bitmap = bmp,
                contentDescription = "Profile photo",
                contentScale = ContentScale.Crop,
                modifier = Modifier.fillMaxSize(),
            )
        } else {
            Text(
                text = (displayName.trim().firstOrNull()?.uppercase() ?: "H"),
                color = Color.White,
                fontWeight = FontWeight.Bold,
            )
        }
    }
}

private data class ChatEntry(
    val isUser: Boolean,
    val text: String,
    val actions: List<AssistantAction> = emptyList(),
)

@Composable
private fun DashboardTab(
    vault: SecureVault,
    primaryAccent: Color,
    status: String,
    emergencyMuted: Boolean,
    meetings: List<CalendarMeeting>,
    alerts: List<TriageAlert>,
    onEmergencyMuteChanged: (Boolean) -> Unit,
    onConnect: () -> Unit,
    onDisconnect: () -> Unit,
    callState: String,
    isCalling: Boolean,
    onToggleCall: () -> Unit,
    onOpenAssistant: () -> Unit,
    onQuickAsk: (String) -> Unit,
    onLaunchTrustedUrl: (String) -> Unit,
    triggers: List<LocalTrigger>,
    onOpenAddTrigger: () -> Unit,
    onRunTrigger: (LocalTrigger) -> Unit,
    onDeleteTrigger: (String) -> Unit,
) {
    var quickPrompt by remember { mutableStateOf("") }
    val hasServer = vault.getHttpApiUrl().isNotBlank() || vault.getWsUrl().isNotBlank()

    LazyColumn(
        contentPadding = PaddingValues(bottom = 16.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        item {
            Card(
                modifier = Modifier.fillMaxWidth(),
                shape = RoundedCornerShape(16.dp),
                colors = CardDefaults.cardColors(containerColor = Color(0xFF162033)),
                border = BorderStroke(1.dp, Color(0xFF263449)),
            ) {
                Row(
                    modifier = Modifier.fillMaxWidth().padding(14.dp),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Column(modifier = Modifier.weight(1f).padding(end = 12.dp)) {
                        Text("Emergency Privacy Mic Mute", fontWeight = FontWeight.Bold)
                        Text("Status: $status", style = MaterialTheme.typography.bodySmall, color = primaryAccent)
                    }
                    Switch(checked = emergencyMuted, onCheckedChange = onEmergencyMuteChanged)
                }
            }
        }
        item {
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(10.dp),
            ) {
                Button(
                    onClick = onConnect,
                    colors = ButtonDefaults.buttonColors(containerColor = primaryAccent),
                    shape = RoundedCornerShape(12.dp),
                    modifier = Modifier.weight(1f),
                ) {
                    Text(
                        "Connect Server",
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                    )
                }
                OutlinedButton(
                    onClick = onDisconnect,
                    shape = RoundedCornerShape(12.dp),
                    modifier = Modifier.weight(1f),
                ) {
                    Text("Disconnect", maxLines = 1)
                }
            }
        }
        item {
            Button(
                onClick = onToggleCall,
                colors = ButtonDefaults.buttonColors(
                    containerColor = if (isCalling) Color(0xFFEF4444) else Color(0xFF38BDF8),
                    contentColor = Color(0xFF04111A),
                ),
                shape = RoundedCornerShape(14.dp),
                modifier = Modifier.fillMaxWidth(),
            ) {
                Text(
                    if (isCalling) "End Voice Call ($callState)" else "Call HeyChatbot (Voice Assistant)",
                    fontWeight = FontWeight.Bold,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )
            }
        }
        item {
            OutlinedButton(
                onClick = onOpenAddTrigger,
                shape = RoundedCornerShape(14.dp),
                border = BorderStroke(1.dp, primaryAccent),
                modifier = Modifier.fillMaxWidth(),
            ) {
                Text(
                    "+ Add Trigger (Link or App Triggering System)",
                    color = primaryAccent,
                    fontWeight = FontWeight.Bold,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )
            }
        }
        if (triggers.isNotEmpty()) {
            item { Text("My Local Triggers (${triggers.size})", style = MaterialTheme.typography.titleMedium) }
            items(triggers) { trig ->
                Card(
                    modifier = Modifier.fillMaxWidth(),
                    shape = RoundedCornerShape(14.dp),
                    colors = CardDefaults.cardColors(containerColor = Color(0xFF0F172A)),
                    border = BorderStroke(1.dp, primaryAccent.copy(alpha = 0.45f)),
                ) {
                    Row(
                        modifier = Modifier.fillMaxWidth().padding(14.dp),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Column(modifier = Modifier.weight(1f).padding(end = 10.dp)) {
                            Text(
                                "${if (trig.kind == "APP") "App Trigger" else "Link Trigger"} • ${trig.title}",
                                style = MaterialTheme.typography.titleSmall,
                                fontWeight = FontWeight.Bold,
                            )
                            Text(
                                if (trig.kind == "APP") {
                                    "${trig.appName} (${trig.actionMode})"
                                } else {
                                    trig.targetUrl
                                },
                                style = MaterialTheme.typography.bodySmall,
                                color = Color(0xFF94A3B8),
                                maxLines = 1,
                                overflow = TextOverflow.Ellipsis,
                            )
                        }
                        Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                            Button(
                                onClick = { onRunTrigger(trig) },
                                colors = ButtonDefaults.buttonColors(containerColor = primaryAccent),
                                shape = RoundedCornerShape(8.dp),
                            ) { Text("Trigger") }
                            OutlinedButton(
                                onClick = { onDeleteTrigger(trig.triggerId) },
                                shape = RoundedCornerShape(8.dp),
                            ) { Text("Del") }
                        }
                    }
                }
            }
        }
        item {
            Card(
                modifier = Modifier.fillMaxWidth(),
                shape = RoundedCornerShape(16.dp),
                colors = CardDefaults.cardColors(containerColor = Color(0xFF0F172A)),
                border = BorderStroke(1.dp, primaryAccent.copy(alpha = 0.5f)),
            ) {
                Column(modifier = Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Text("Ask Render AI Assistant", style = MaterialTheme.typography.titleSmall, fontWeight = FontWeight.Bold)
                        OutlinedButton(onClick = onOpenAssistant, shape = RoundedCornerShape(8.dp)) {
                            Text("Open Full Chat", maxLines = 1)
                        }
                    }
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.spacedBy(8.dp),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        OutlinedTextField(
                            value = quickPrompt,
                            onValueChange = { quickPrompt = it },
                            placeholder = { Text("Ask to open Meet, set alarm, check orb...") },
                            singleLine = true,
                            modifier = Modifier.weight(1f),
                        )
                        Button(
                            onClick = {
                                if (quickPrompt.isNotBlank()) {
                                    val q = quickPrompt
                                    quickPrompt = ""
                                    onQuickAsk(q)
                                }
                            },
                            colors = ButtonDefaults.buttonColors(containerColor = primaryAccent),
                            shape = RoundedCornerShape(10.dp),
                        ) {
                            Icon(Icons.Default.PlayArrow, contentDescription = "Send")
                        }
                    }
                }
            }
        }
        item { Text("Today's Meetings (Sleep-Wake Alarm Enabled)", style = MaterialTheme.typography.titleMedium) }
        items(meetings) { meeting ->
            Card(
                modifier = Modifier.fillMaxWidth(),
                shape = RoundedCornerShape(14.dp),
                colors = CardDefaults.cardColors(containerColor = Color(0xFF0F172A)),
                border = BorderStroke(1.dp, Color(0xFF263449)),
            ) {
                Column(modifier = Modifier.padding(14.dp)) {
                    Text(meeting.title, style = MaterialTheme.typography.titleSmall, fontWeight = FontWeight.Bold)
                    Text(meeting.startIso, style = MaterialTheme.typography.bodySmall, color = Color(0xFF94A3B8))
                    meeting.meetingUrl?.let { url ->
                        Spacer(modifier = Modifier.height(8.dp))
                        Button(onClick = { onLaunchTrustedUrl(url) }, shape = RoundedCornerShape(10.dp)) {
                            Text("Join Trusted Meeting")
                        }
                    }
                }
            }
        }
        item { Text("Email Triage Alerts", style = MaterialTheme.typography.titleMedium) }
        items(alerts) { alert ->
            Card(
                modifier = Modifier.fillMaxWidth(),
                shape = RoundedCornerShape(14.dp),
                colors = CardDefaults.cardColors(containerColor = Color(0xFF0F172A)),
                border = BorderStroke(1.dp, Color(0xFF263449)),
            ) {
                Column(modifier = Modifier.padding(14.dp)) {
                    Text(alert.category, style = MaterialTheme.typography.labelLarge, color = primaryAccent)
                    Text(alert.summary, style = MaterialTheme.typography.bodyMedium)
                    Spacer(modifier = Modifier.height(8.dp))
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        OutlinedButton(onClick = { onLaunchTrustedUrl("https://mail.google.com/mail/u/0/#inbox") }) {
                            Text("Open Mail")
                        }
                        OutlinedButton(onClick = { onLaunchTrustedUrl("https://mail.google.com/mail/?view=cm&fs=1") }) {
                            Text("Draft Reply")
                        }
                    }
                }
            }
        }
    }
}

@Composable
private fun AddTriggerPopupDialog(
    userId: String,
    primaryAccent: Color,
    triggersStore: AppTriggersStore,
    onDismiss: () -> Unit,
    onSaved: () -> Unit,
) {
    val context = LocalContext.current
    var stepMode by remember { mutableStateOf("CHOOSE") }
    var title by remember { mutableStateOf("") }
    var urlInput by remember { mutableStateOf("https://meet.google.com") }
    var searchApp by remember { mutableStateOf("") }
    var selectedApp by remember { mutableStateOf<InstalledAppInfo?>(null) }
    var actionMode by remember { mutableStateOf("OPEN_NOW") }
    var triggerPhrase by remember { mutableStateOf("") }
    var errText by remember { mutableStateOf<String?>(null) }
    var installedApps by remember { mutableStateOf<List<InstalledAppInfo>>(emptyList()) }

    LaunchedEffect(stepMode) {
        if (stepMode == "APP" && installedApps.isEmpty()) {
            installedApps = withContext(Dispatchers.IO) {
                AppTriggersStore.loadInstalledLaunchableApps(context)
            }
        }
    }

    AlertDialog(
        onDismissRequest = onDismiss,
        containerColor = Color(0xFF0F172A),
        title = {
            Text(
                when (stepMode) {
                    "LINK" -> "Option 1: Continue with a Link"
                    "APP" -> "Option 2: App Triggering System"
                    else -> "Choose Trigger Option"
                },
                fontWeight = FontWeight.Bold,
            )
        },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
                if (errText != null) {
                    Text(errText!!, color = Color(0xFFF87171), style = MaterialTheme.typography.bodySmall)
                }
                when (stepMode) {
                    "CHOOSE" -> {
                        Text(
                            "Select how you want to set up this trigger:",
                            style = MaterialTheme.typography.bodySmall,
                            color = Color(0xFF94A3B8),
                        )
                        Card(
                            modifier = Modifier.fillMaxWidth().clickable { stepMode = "LINK" },
                            shape = RoundedCornerShape(14.dp),
                            colors = CardDefaults.cardColors(containerColor = Color(0xFF162033)),
                            border = BorderStroke(1.dp, primaryAccent),
                        ) {
                            Column(modifier = Modifier.padding(14.dp)) {
                                Text("1. Continue with any Link", fontWeight = FontWeight.Bold, color = primaryAccent)
                                Text(
                                    "Enter a Google Meet, Zoom, Teams, coding, or HTTPS link to open or schedule.",
                                    style = MaterialTheme.typography.bodySmall,
                                    color = Color(0xFFCBD5E1),
                                )
                            }
                        }
                        Card(
                            modifier = Modifier.fillMaxWidth().clickable { stepMode = "APP" },
                            shape = RoundedCornerShape(14.dp),
                            colors = CardDefaults.cardColors(containerColor = Color(0xFF162033)),
                            border = BorderStroke(1.dp, Color(0xFF38BDF8)),
                        ) {
                            Column(modifier = Modifier.padding(14.dp)) {
                                Text("2. App Triggering System", fontWeight = FontWeight.Bold, color = Color(0xFF38BDF8))
                                Text(
                                    "Browse installed apps on your phone, select one app, and choose what action to run.",
                                    style = MaterialTheme.typography.bodySmall,
                                    color = Color(0xFFCBD5E1),
                                )
                            }
                        }
                    }

                    "LINK" -> {
                        LazyRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                            val presets = listOf(
                                "Google Meet" to "https://meet.google.com",
                                "Zoom" to "https://zoom.us",
                                "Gmail" to "https://mail.google.com/mail/u/0/#inbox",
                                "Calendar" to "https://calendar.google.com",
                                "LeetCode" to "https://leetcode.com",
                            )
                            items(presets) { (lbl, link) ->
                                FilterChip(
                                    selected = urlInput == link,
                                    onClick = {
                                        urlInput = link
                                        if (title.isBlank()) title = lbl
                                    },
                                    label = { Text(lbl, maxLines = 1) },
                                )
                            }
                        }
                        OutlinedTextField(
                            value = title,
                            onValueChange = { title = it },
                            label = { Text("Trigger Name (e.g. Placement Meet)") },
                            modifier = Modifier.fillMaxWidth(),
                        )
                        OutlinedTextField(
                            value = urlInput,
                            onValueChange = { urlInput = it },
                            label = { Text("HTTPS Link (https://...)") },
                            modifier = Modifier.fillMaxWidth(),
                        )
                        LazyRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                            items(
                                listOf(
                                    "OPEN_NOW" to "Open Link",
                                    "OPEN_WITH_ALARM" to "Open + 5s Alarm",
                                    "VOICE_ANNOUNCE" to "Open + Voice",
                                )
                            ) { (mode, lbl) ->
                                FilterChip(
                                    selected = actionMode == mode,
                                    onClick = { actionMode = mode },
                                    label = { Text(lbl, maxLines = 1) },
                                )
                            }
                        }
                    }

                    "APP" -> {
                        OutlinedTextField(
                            value = searchApp,
                            onValueChange = { searchApp = it },
                            label = { Text("Search installed apps") },
                            singleLine = true,
                            modifier = Modifier.fillMaxWidth(),
                        )
                        val filtered = installedApps.filter {
                            searchApp.isBlank() ||
                                it.appName.contains(searchApp, ignoreCase = true) ||
                                it.packageName.contains(searchApp, ignoreCase = true)
                        }
                        LazyColumn(
                            modifier = Modifier.fillMaxWidth().height(170.dp),
                            verticalArrangement = Arrangement.spacedBy(6.dp),
                        ) {
                            items(filtered) { app ->
                                val isSel = selectedApp?.packageName == app.packageName
                                Card(
                                    modifier = Modifier.fillMaxWidth().clickable {
                                        selectedApp = app
                                        if (title.isBlank()) title = app.appName
                                    },
                                    colors = CardDefaults.cardColors(
                                        containerColor = if (isSel) primaryAccent.copy(alpha = 0.22f) else Color(0xFF162033)
                                    ),
                                    border = BorderStroke(
                                        1.dp,
                                        if (isSel) primaryAccent else Color(0xFF263449),
                                    ),
                                ) {
                                    Column(modifier = Modifier.padding(10.dp)) {
                                        Text(app.appName, fontWeight = FontWeight.Bold, maxLines = 1, overflow = TextOverflow.Ellipsis)
                                        Text(app.packageName, style = MaterialTheme.typography.labelSmall, color = Color(0xFF94A3B8), maxLines = 1)
                                    }
                                }
                            }
                        }
                        LazyRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                            items(
                                listOf(
                                    "OPEN_NOW" to "Launch App",
                                    "OPEN_WITH_ALARM" to "Launch + 5s Alarm",
                                    "VOICE_ANNOUNCE" to "Launch + Speak",
                                )
                            ) { (mode, lbl) ->
                                FilterChip(
                                    selected = actionMode == mode,
                                    onClick = { actionMode = mode },
                                    label = { Text(lbl, maxLines = 1) },
                                )
                            }
                        }
                        OutlinedTextField(
                            value = triggerPhrase,
                            onValueChange = { triggerPhrase = it },
                            label = { Text("Voice Trigger Keyword (optional)") },
                            singleLine = true,
                            modifier = Modifier.fillMaxWidth(),
                        )
                    }
                }
            }
        },
        confirmButton = {
            if (stepMode == "LINK" || stepMode == "APP") {
                Button(
                    onClick = {
                        runCatching {
                            if (stepMode == "LINK") {
                                triggersStore.addLinkTrigger(
                                    userId = userId,
                                    title = title,
                                    url = urlInput,
                                    actionMode = actionMode,
                                    triggerPhrase = triggerPhrase,
                                )
                            } else {
                                val app = selectedApp ?: error("Tap an app from the list first")
                                triggersStore.addAppTrigger(
                                    userId = userId,
                                    title = title,
                                    appName = app.appName,
                                    packageName = app.packageName,
                                    actionMode = actionMode,
                                    triggerPhrase = triggerPhrase,
                                )
                            }
                        }.onSuccess {
                            onSaved()
                        }.onFailure { err ->
                            errText = err.message
                        }
                    },
                    colors = ButtonDefaults.buttonColors(containerColor = primaryAccent),
                ) { Text("Save Trigger") }
            }
        },
        dismissButton = {
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                if (stepMode != "CHOOSE") {
                    OutlinedButton(onClick = {
                        errText = null
                        stepMode = "CHOOSE"
                    }) { Text("Back") }
                }
                OutlinedButton(onClick = onDismiss) { Text("Cancel") }
            }
        },
    )
}

@Composable
private fun AssistantTab(
    primaryAccent: Color,
    wakePhrase: String,
    chatFeed: List<ChatEntry>,
    busy: Boolean,
    callState: String,
    isCalling: Boolean,
    onToggleCall: () -> Unit,
    onCustomizeWake: () -> Unit,
    onSendPrompt: (String) -> Unit,
    onExecuteAction: (AssistantAction) -> Unit,
) {
    var draft by remember { mutableStateOf("") }

    Column(modifier = Modifier.fillMaxSize(), verticalArrangement = Arrangement.spacedBy(10.dp)) {
        Button(
            onClick = onToggleCall,
            colors = ButtonDefaults.buttonColors(
                containerColor = if (isCalling) Color(0xFFEF4444) else primaryAccent,
                contentColor = Color(0xFF04120C),
            ),
            shape = RoundedCornerShape(12.dp),
            modifier = Modifier.fillMaxWidth(),
        ) {
            Text(
                if (isCalling) "End Call ($callState)" else "Call ($callState)",
                fontWeight = FontWeight.Bold,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
            )
        }
        LazyRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            val quickCmds = listOf(
                wakePhrase.ifBlank { "Hey Chatbot" },
                "Save staff note locally",
                "Ring wakeup alarm",
                "Open Google Meet",
                "Start Floating Orb",
            )
            items(quickCmds) { cmd ->
                FilterChip(
                    selected = false,
                    onClick = { onSendPrompt(cmd) },
                    label = { Text(cmd, maxLines = 1) },
                )
            }
            item {
                FilterChip(
                    selected = false,
                    onClick = onCustomizeWake,
                    label = { Text("Customize Sentence", maxLines = 1) },
                )
            }
        }

        LazyColumn(
            modifier = Modifier.weight(1f).fillMaxWidth(),
            verticalArrangement = Arrangement.spacedBy(10.dp),
            contentPadding = PaddingValues(vertical = 4.dp),
        ) {
            items(chatFeed) { entry ->
                val bg = if (entry.isUser) Color(0xFF1E293B) else Color(0xFF0F172A)
                val borderCol = if (entry.isUser) Color(0xFF334155) else primaryAccent.copy(alpha = 0.55f)
                Card(
                    modifier = Modifier.fillMaxWidth(),
                    shape = RoundedCornerShape(14.dp),
                    colors = CardDefaults.cardColors(containerColor = bg),
                    border = BorderStroke(1.dp, borderCol),
                ) {
                    Column(modifier = Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                        Text(
                            if (entry.isUser) "You" else "Hey Chatbot (Local Memory)",
                            style = MaterialTheme.typography.labelSmall,
                            color = if (entry.isUser) Color(0xFF94A3B8) else primaryAccent,
                            fontWeight = FontWeight.Bold,
                        )
                        Text(entry.text, style = MaterialTheme.typography.bodyMedium)
                        if (entry.actions.isNotEmpty()) {
                            LazyRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                                items(entry.actions) { act ->
                                    Button(
                                        onClick = { onExecuteAction(act) },
                                        colors = ButtonDefaults.buttonColors(containerColor = primaryAccent),
                                        shape = RoundedCornerShape(10.dp),
                                    ) {
                                        Text(act.label, maxLines = 1, overflow = TextOverflow.Ellipsis)
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }

        Row(
            modifier = Modifier.fillMaxWidth().imePadding(),
            horizontalArrangement = Arrangement.spacedBy(8.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            OutlinedTextField(
                value = draft,
                onValueChange = { draft = it },
                placeholder = { Text(if (busy) "Waiting for server AI..." else "Message AI or trigger an action...") },
                singleLine = true,
                modifier = Modifier.weight(1f),
            )
            Button(
                onClick = {
                    val msg = draft.trim()
                    if (msg.isNotEmpty()) {
                        draft = ""
                        onSendPrompt(msg)
                    }
                },
                enabled = !busy,
                colors = ButtonDefaults.buttonColors(containerColor = primaryAccent),
                shape = RoundedCornerShape(12.dp),
            ) {
                Text(if (busy) "..." else "Ask", fontWeight = FontWeight.Bold)
            }
        }
    }
}

@Composable
private fun ProfilesAndAlarmsTab(
    prefs: UserAlarmPreferences,
    primaryAccent: Color,
    overlayGranted: Boolean,
    exactAlarmGranted: Boolean,
    onUpdatePrefs: (UserAlarmPreferences) -> Unit,
    onRequestExactAlarm: () -> Unit,
    onRequestOverlay: () -> Unit,
    onTestAlarm: () -> Unit,
    onStartFloatingOrb: () -> Unit,
    onStopFloatingOrb: () -> Unit,
) {
    LazyColumn(
        contentPadding = PaddingValues(bottom = 16.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        item {
            Text("Active Profile", style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold)
            Spacer(modifier = Modifier.height(6.dp))
            LazyRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                val profiles = listOf("Internship & Placement", "Academic & Classes", "All Meetings")
                items(profiles) { profile ->
                    FilterChip(
                        selected = prefs.activeProfile == profile,
                        onClick = { onUpdatePrefs(prefs.copy(activeProfile = profile)) },
                        label = { Text(profile, maxLines = 1) },
                    )
                }
            }
        }
        item {
            Text("Ring Alarm Before Meeting", style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold)
            Spacer(modifier = Modifier.height(6.dp))
            LazyRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                items(listOf(1, 5, 10)) { mins ->
                    FilterChip(
                        selected = prefs.alarmLeadMinutes == mins,
                        onClick = { onUpdatePrefs(prefs.copy(alarmLeadMinutes = mins)) },
                        label = { Text("T - $mins min", maxLines = 1) },
                    )
                }
            }
        }
        item {
            Card(
                modifier = Modifier.fillMaxWidth(),
                shape = RoundedCornerShape(14.dp),
                colors = CardDefaults.cardColors(containerColor = Color(0xFF0F172A)),
                border = BorderStroke(1.dp, Color(0xFF263449)),
            ) {
                Row(
                    modifier = Modifier.fillMaxWidth().padding(14.dp),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Text(
                        "Auto-open meeting page after alarm",
                        modifier = Modifier.weight(1f).padding(end = 12.dp),
                    )
                    Switch(
                        checked = prefs.autoOpenMeetingLink,
                        onCheckedChange = { onUpdatePrefs(prefs.copy(autoOpenMeetingLink = it)) },
                    )
                }
            }
        }
        item {
            Button(
                onClick = {
                    if (exactAlarmGranted) onTestAlarm() else onRequestExactAlarm()
                },
                modifier = Modifier.fillMaxWidth(),
                shape = RoundedCornerShape(12.dp),
            ) {
                Text(
                    if (exactAlarmGranted) {
                        "Test 5s Sleep Alarm (Lock phone to verify)"
                    } else {
                        "Enable & Test 5s Sleep Alarm"
                    },
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )
            }
        }
        item {
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(10.dp),
            ) {
                Button(
                    onClick = {
                        if (overlayGranted) onStartFloatingOrb() else onRequestOverlay()
                    },
                    colors = ButtonDefaults.buttonColors(containerColor = primaryAccent),
                    shape = RoundedCornerShape(12.dp),
                    modifier = Modifier.weight(1f),
                ) {
                    Text("Start Floating Orb", maxLines = 1, overflow = TextOverflow.Ellipsis)
                }
                OutlinedButton(
                    onClick = onStopFloatingOrb,
                    shape = RoundedCornerShape(12.dp),
                    modifier = Modifier.weight(1f),
                ) {
                    Text("Hide Orb", maxLines = 1)
                }
            }
        }
    }
}

@Composable
private fun ProfileCustomizeTab(
    session: MobileUserSession,
    prefs: UserAlarmPreferences,
    avatarPath: String?,
    primaryAccent: Color,
    authRepo: AuthRepository,
    onPickAvatar: () -> Unit,
    onTestWakeReply: (String) -> Unit,
    onProfileSaved: (MobileUserSession, UserAlarmPreferences) -> Unit,
    onLoggedOut: () -> Unit,
) {
    val scope = rememberCoroutineScope()
    var displayName by remember { mutableStateOf(session.displayName) }
    var activeProfile by remember { mutableStateOf(prefs.activeProfile) }
    var accentHex by remember { mutableStateOf(prefs.accentColorHex) }
    var wakePhraseInput by remember { mutableStateOf(prefs.customWakePhrase) }
    var wakeReplyInput by remember { mutableStateOf(prefs.customWakeReply) }
    var autoWakeInput by remember { mutableStateOf(prefs.autoWakeListen) }
    var currentPw by remember { mutableStateOf("") }
    var newPw by remember { mutableStateOf("") }
    var message by remember { mutableStateOf<String?>(null) }

    LazyColumn(
        contentPadding = PaddingValues(bottom = 16.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        item {
            Card(
                modifier = Modifier.fillMaxWidth(),
                shape = RoundedCornerShape(16.dp),
                colors = CardDefaults.cardColors(containerColor = Color(0xFF0F172A)),
                border = BorderStroke(1.dp, Color(0xFF263449)),
            ) {
                Row(
                    modifier = Modifier.fillMaxWidth().padding(16.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    CircularUserAvatar(
                        avatarPath = avatarPath,
                        displayName = displayName,
                        accentColor = primaryAccent,
                        size = 64.dp,
                    )
                    Spacer(modifier = Modifier.width(14.dp))
                    Column(modifier = Modifier.weight(1f)) {
                        Text(displayName, style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold)
                        Text("@${session.userId} • ${session.email}", style = MaterialTheme.typography.bodySmall, color = Color(0xFF94A3B8))
                        Spacer(modifier = Modifier.height(6.dp))
                        OutlinedButton(onClick = onPickAvatar, shape = RoundedCornerShape(10.dp)) {
                            Text("Choose Profile Image")
                        }
                    }
                }
            }
        }

        if (message != null) {
            item {
                Card(colors = CardDefaults.cardColors(containerColor = Color(0xFF064E3B))) {
                    Text(message!!, modifier = Modifier.padding(10.dp), color = Color.White)
                }
            }
        }

        item {
            Text("Theme Accent Color", style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold)
            Spacer(modifier = Modifier.height(6.dp))
            LazyRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                items(THEME_PALETTE) { (label, hex) ->
                    val swatchColor = parseAccentColor(hex)
                    FilterChip(
                        selected = accentHex.equals(hex, ignoreCase = true),
                        onClick = {
                            accentHex = hex
                            onProfileSaved(session, prefs.copy(accentColorHex = hex))
                        },
                        label = { Text(label, maxLines = 1) },
                        leadingIcon = {
                            Box(
                                modifier = Modifier
                                    .size(12.dp)
                                    .clip(CircleShape)
                                    .background(swatchColor)
                            )
                        },
                    )
                }
            }
        }

        item {
            OutlinedTextField(
                value = accentHex,
                onValueChange = { accentHex = it },
                label = { Text("Custom Theme Hex (#RRGGBB)") },
                modifier = Modifier.fillMaxWidth(),
            )
        }
        item {
            OutlinedTextField(
                value = displayName,
                onValueChange = { displayName = it },
                label = { Text("Display Name") },
                modifier = Modifier.fillMaxWidth(),
            )
        }
        item {
            OutlinedTextField(
                value = activeProfile,
                onValueChange = { activeProfile = it },
                label = { Text("Active Profile") },
                modifier = Modifier.fillMaxWidth(),
            )
        }
        item {
            Button(
                onClick = {
                    scope.launch {
                        val validHex = if (Regex("^#[0-9A-Fa-f]{6}$").matches(accentHex.trim())) {
                            accentHex.trim().uppercase()
                        } else {
                            prefs.accentColorHex
                        }
                        val updatedPrefs = prefs.copy(
                            activeProfile = activeProfile.ifBlank { prefs.activeProfile },
                            accentColorHex = validHex,
                        )
                        val res = withContext(Dispatchers.IO) {
                            authRepo.updateProfile(displayName, updatedPrefs)
                        }
                        res.onSuccess { newSess ->
                            message = "Profile, photo & theme colors saved."
                            onProfileSaved(newSess, updatedPrefs)
                        }.onFailure { err ->
                            message = err.message
                        }
                    }
                },
                modifier = Modifier.fillMaxWidth(),
                shape = RoundedCornerShape(12.dp),
            ) { Text("Save Profile & Theme Colors", fontWeight = FontWeight.Bold) }
        }
        item {
            Card(
                modifier = Modifier.fillMaxWidth(),
                shape = RoundedCornerShape(14.dp),
                colors = CardDefaults.cardColors(containerColor = Color(0xFF0F172A)),
                border = BorderStroke(1.dp, Color(0xFF263449)),
            ) {
                Column(modifier = Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                    Text("Custom Hey Chatbot Wake & Sentence", style = MaterialTheme.typography.titleSmall, fontWeight = FontWeight.Bold)
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Text(
                            "Hands-free voice wake when app is open",
                            style = MaterialTheme.typography.bodySmall,
                            modifier = Modifier.weight(1f).padding(end = 8.dp),
                        )
                        Switch(
                            checked = autoWakeInput,
                            onCheckedChange = { autoWakeInput = it },
                        )
                    }
                    OutlinedTextField(
                        value = wakePhraseInput,
                        onValueChange = { wakePhraseInput = it },
                        label = { Text("Wake Phrase (e.g. Hey Chatbot / Hey HR Bot)") },
                        singleLine = true,
                        modifier = Modifier.fillMaxWidth(),
                    )
                    OutlinedTextField(
                        value = wakeReplyInput,
                        onValueChange = { wakeReplyInput = it },
                        label = { Text("Custom Spoken Reply Sentence") },
                        minLines = 2,
                        maxLines = 4,
                        modifier = Modifier.fillMaxWidth(),
                    )
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.spacedBy(8.dp),
                    ) {
                        OutlinedButton(
                            onClick = {
                                onTestWakeReply(wakeReplyInput.trim().ifBlank { SecureVault.DEFAULT_WAKE_REPLY })
                            },
                            modifier = Modifier.weight(1f),
                            shape = RoundedCornerShape(10.dp),
                        ) { Text("Test Voice", maxLines = 1) }
                        Button(
                            onClick = {
                                val updated = prefs.copy(
                                    customWakePhrase = wakePhraseInput.trim().ifBlank { SecureVault.DEFAULT_WAKE_PHRASE },
                                    customWakeReply = wakeReplyInput.trim().ifBlank { SecureVault.DEFAULT_WAKE_REPLY },
                                    autoWakeListen = autoWakeInput,
                                )
                                onProfileSaved(session, updated)
                                message = "Saved custom wake phrase '${updated.customWakePhrase}' & spoken reply."
                            },
                            colors = ButtonDefaults.buttonColors(containerColor = primaryAccent),
                            modifier = Modifier.weight(1f),
                            shape = RoundedCornerShape(10.dp),
                        ) { Text("Save Sentence", maxLines = 1) }
                    }
                }
            }
        }
        item {
            Card(
                modifier = Modifier.fillMaxWidth(),
                shape = RoundedCornerShape(14.dp),
                colors = CardDefaults.cardColors(containerColor = Color(0xFF0F172A)),
                border = BorderStroke(1.dp, Color(0xFF263449)),
            ) {
                Column(modifier = Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    Text("Account Password Security", style = MaterialTheme.typography.titleSmall, fontWeight = FontWeight.Bold)
                    if (session.authProvider != "google") {
                        OutlinedTextField(
                            value = currentPw,
                            onValueChange = { currentPw = it },
                            label = { Text("Current Password") },
                            visualTransformation = PasswordVisualTransformation(),
                            modifier = Modifier.fillMaxWidth(),
                        )
                    }
                    OutlinedTextField(
                        value = newPw,
                        onValueChange = { newPw = it },
                        label = { Text("New Account Password (min 8 chars)") },
                        visualTransformation = PasswordVisualTransformation(),
                        modifier = Modifier.fillMaxWidth(),
                    )
                    OutlinedButton(
                        onClick = {
                            scope.launch {
                                val res = withContext(Dispatchers.IO) { authRepo.changePassword(currentPw, newPw) }
                                res.onSuccess {
                                    currentPw = ""
                                    newPw = ""
                                    message = "Account password saved. You can sign in using your User ID/Email & Password."
                                }.onFailure { err ->
                                    message = err.message
                                }
                            }
                        },
                        modifier = Modifier.fillMaxWidth(),
                        shape = RoundedCornerShape(10.dp),
                    ) { Text("Set / Update Account Password") }
                }
            }
        }
        item {
            OutlinedButton(
                onClick = onLoggedOut,
                modifier = Modifier.fillMaxWidth(),
                shape = RoundedCornerShape(12.dp),
            ) { Text("Logout") }
        }
    }
}

private fun saveAvatarToInternalStorage(context: Context, userId: String, uri: Uri): String? {
    return runCatching {
        val dir = File(context.filesDir, "avatars").apply { mkdirs() }
        val outFile = File(dir, "$userId.jpg")
        val decoded = context.contentResolver.openInputStream(uri)?.use { stream ->
            BitmapFactory.decodeStream(stream)
        } ?: return null
        val scaled = Bitmap.createScaledBitmap(decoded, 256, 256, true)
        FileOutputStream(outFile).use { fos ->
            scaled.compress(Bitmap.CompressFormat.JPEG, 88, fos)
        }
        if (scaled !== decoded) scaled.recycle()
        decoded.recycle()
        outFile.absolutePath
    }.getOrNull()
}

private fun isIgnoringBatteryOptimizations(context: Context): Boolean {
    val pm = context.getSystemService(Context.POWER_SERVICE) as PowerManager
    return pm.isIgnoringBatteryOptimizations(context.packageName)
}
