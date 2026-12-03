package com.heychatbot.mobile

import android.Manifest
import android.annotation.SuppressLint
import android.app.Activity
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.media.projection.MediaProjectionManager
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.PowerManager
import android.provider.Settings
import androidx.activity.ComponentActivity
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.Image
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.AccountCircle
import androidx.compose.material.icons.filled.Home
import androidx.compose.material.icons.filled.Lock
import androidx.compose.material.icons.filled.Menu
import androidx.compose.material.icons.filled.Notifications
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
import androidx.compose.material3.NavigationDrawerItem
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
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
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.unit.dp
import androidx.core.content.ContextCompat
import com.heychatbot.mobile.alarms.MeetingAlarmScheduler
import com.heychatbot.mobile.network.AwsWebSocketClient
import com.heychatbot.mobile.network.CalendarMeeting
import com.heychatbot.mobile.network.TriageAlert
import com.heychatbot.mobile.overlay.FloatingAssistantService
import com.heychatbot.mobile.security.AuthRepository
import com.heychatbot.mobile.security.MobileUserSession
import com.heychatbot.mobile.security.SecureVault
import com.heychatbot.mobile.security.UserAlarmPreferences
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

class MainActivity : ComponentActivity() {

    private lateinit var vault: SecureVault
    private lateinit var authRepo: AuthRepository
    private var wsClient: AwsWebSocketClient? = null
    private var latestEphemeralToken: String? = null
    private var projectionResultCode: Int = Activity.RESULT_CANCELED
    private var projectionDataIntent: Intent? = null

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        vault = SecureVault(this)
        authRepo = AuthRepository(vault)

        setContent {
            MaterialTheme(
                colorScheme = darkColorScheme(
                    primary = Color(0xFF10B981),
                    secondary = Color(0xFF38BDF8),
                    background = Color(0xFF0B1120),
                    surface = Color(0xFF0F172A),
                    surfaceVariant = Color(0xFF1E293B),
                )
            ) {
                Surface(modifier = Modifier.fillMaxSize()) {
                    HeyChatbotMobileRoot(
                        vault = vault,
                        authRepo = authRepo,
                        onLaunchTrustedUrl = { url -> openTrustedUrl(url) },
                        onConnectRequested = { url, token, onStatus, onAlert, onMeetings ->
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
        }
    }

    private fun startFloatingOrbService() {
        val intent = Intent(this, FloatingAssistantService::class.java).apply {
            putExtra(FloatingAssistantService.EXTRA_PROJECTION_RESULT_CODE, projectionResultCode)
            projectionDataIntent?.let { putExtra(FloatingAssistantService.EXTRA_PROJECTION_DATA, it) }
            latestEphemeralToken?.let { putExtra(FloatingAssistantService.EXTRA_GEMINI_TOKEN, it) }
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
    onLaunchTrustedUrl: (String) -> Unit,
    onConnectRequested: (
        wsUrl: String,
        token: String,
        onStatus: (String) -> Unit,
        onAlert: (TriageAlert) -> Unit,
        onMeetings: (List<CalendarMeeting>) -> Unit,
    ) -> Unit,
    onDisconnectRequested: () -> Unit,
    onScreenProjectionGranted: (Int, Intent?) -> Unit,
    onStartFloatingOrb: () -> Unit,
    onStopFloatingOrb: () -> Unit,
) {
    var session by remember { mutableStateOf(authRepo.currentSession()) }

    if (session == null) {
        AuthGateScreen(
            authRepo = authRepo,
            onAuthenticated = { newSession -> session = newSession },
        )
    } else {
        AuthenticatedDrawerWorkspace(
            session = session!!,
            vault = vault,
            authRepo = authRepo,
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

@Composable
private fun AuthGateScreen(
    authRepo: AuthRepository,
    onAuthenticated: (MobileUserSession) -> Unit,
) {
    val scope = rememberCoroutineScope()
    var authTab by remember { mutableIntStateOf(0) } // 0=Login, 1=Signup, 2=Reset
    var userId by remember { mutableStateOf("") }
    var email by remember { mutableStateOf("") }
    var password by remember { mutableStateOf("") }
    var resetCode by remember { mutableStateOf("") }
    var errorMsg by remember { mutableStateOf<String?>(null) }
    var infoMsg by remember { mutableStateOf<String?>(null) }
    var showGoogleDialog by remember { mutableStateOf(false) }

    if (showGoogleDialog) {
        var gEmail by remember { mutableStateOf("") }
        var gName by remember { mutableStateOf("") }
        AlertDialog(
            onDismissRequest = { showGoogleDialog = false },
            title = { Text("Continue with Google") },
            text = {
                Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    Text("Sign in with your Google email without creating a password.")
                    OutlinedTextField(
                        value = gEmail,
                        onValueChange = { gEmail = it },
                        label = { Text("Google Email ID") },
                        modifier = Modifier.fillMaxWidth(),
                    )
                    OutlinedTextField(
                        value = gName,
                        onValueChange = { gName = it },
                        label = { Text("Display Name (optional)") },
                        modifier = Modifier.fillMaxWidth(),
                    )
                }
            },
            confirmButton = {
                Button(onClick = {
                    scope.launch {
                        val res = withContext(Dispatchers.IO) {
                            authRepo.continueWithGoogle(gEmail, gName)
                        }
                        res.onSuccess {
                            showGoogleDialog = false
                            onAuthenticated(it)
                        }.onFailure { err ->
                            errorMsg = err.message
                            showGoogleDialog = false
                        }
                    }
                }) { Text("Continue") }
            },
            dismissButton = {
                OutlinedButton(onClick = { showGoogleDialog = false }) { Text("Cancel") }
            },
        )
    }

    LazyColumn(
        modifier = Modifier
            .fillMaxSize()
            .padding(20.dp),
        horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        item {
            Spacer(modifier = Modifier.height(12.dp))
            Image(
                painter = painterResource(id = R.drawable.ic_hey_chatbot_logo),
                contentDescription = "Hey Chatbot Logo",
                modifier = Modifier.size(84.dp),
            )
            Spacer(modifier = Modifier.height(8.dp))
            Text("Hey Chatbot", style = MaterialTheme.typography.headlineMedium, fontWeight = FontWeight.Bold)
            Text("Hybrid AI Co-Pilot & Sleep-Proof Meeting Assistant", style = MaterialTheme.typography.bodySmall)
        }

        item {
            TabRow(selectedTabIndex = authTab) {
                listOf("Sign In", "Create Account", "Reset Password").forEachIndexed { idx, label ->
                    Tab(
                        selected = authTab == idx,
                        onClick = {
                            authTab = idx
                            errorMsg = null
                            infoMsg = null
                        },
                        text = { Text(label, maxLines = 1) },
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
            Card(modifier = Modifier.fillMaxWidth()) {
                Column(
                    modifier = Modifier.padding(16.dp),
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
                            ) { Text("Sign In") }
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
                            ) { Text("Create Account") }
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
                            ) { Text("Reset Password") }
                        }
                    }

                    HorizontalDivider(modifier = Modifier.padding(vertical = 4.dp))
                    Button(
                        onClick = { showGoogleDialog = true },
                        colors = ButtonDefaults.buttonColors(
                            containerColor = Color.White,
                            contentColor = Color(0xFF0F172A),
                        ),
                        modifier = Modifier.fillMaxWidth(),
                    ) {
                        Text("G   Continue with Google", fontWeight = FontWeight.Bold)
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
    vault: SecureVault,
    authRepo: AuthRepository,
    onSessionUpdated: (MobileUserSession) -> Unit,
    onLoggedOut: () -> Unit,
    onLaunchTrustedUrl: (String) -> Unit,
    onConnectRequested: (
        wsUrl: String,
        token: String,
        onStatus: (String) -> Unit,
        onAlert: (TriageAlert) -> Unit,
        onMeetings: (List<CalendarMeeting>) -> Unit,
    ) -> Unit,
    onDisconnectRequested: () -> Unit,
    onScreenProjectionGranted: (Int, Intent?) -> Unit,
    onStartFloatingOrb: () -> Unit,
    onStopFloatingOrb: () -> Unit,
) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    val drawerState = rememberDrawerState(DrawerValue.Closed)
    var selectedSection by remember { mutableIntStateOf(0) } // 0=Dashboard, 1=Permissions, 2=Alarms/Orb, 3=Profile
    var status by remember { mutableStateOf("Idle") }
    var emergencyMuted by remember { mutableStateOf(false) }
    var prefs by remember { mutableStateOf(vault.getPreferences()) }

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

    val micLauncher = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) {
        micGranted = it
    }
    val notifLauncher = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) {
        notifGranted = it
    }
    val settingsRefreshLauncher = rememberLauncherForActivityResult(
        ActivityResultContracts.StartActivityForResult()
    ) {
        exactAlarmGranted = MeetingAlarmScheduler.canScheduleExactAlarms(context)
        overlayGranted = Settings.canDrawOverlays(context)
        batteryUnrestricted = isIgnoringBatteryOptimizations(context)
    }
    val screenCaptureLauncher = rememberLauncherForActivityResult(
        ActivityResultContracts.StartActivityForResult()
    ) { res ->
        val granted = res.resultCode == Activity.RESULT_OK && res.data != null
        screenGrabGranted = granted
        if (granted) onScreenProjectionGranted(res.resultCode, res.data)
    }

    val alerts = remember { mutableStateListOf<TriageAlert>() }
    val meetings = remember { mutableStateListOf<CalendarMeeting>() }

    ModalNavigationDrawer(
        drawerState = drawerState,
        drawerContent = {
            ModalDrawerSheet {
                // Side Header with Logo, User ID, Email & Profile
                Column(
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(18.dp),
                    verticalArrangement = Arrangement.spacedBy(6.dp),
                ) {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Image(
                            painter = painterResource(id = R.drawable.ic_hey_chatbot_logo),
                            contentDescription = "Hey Chatbot Logo",
                            modifier = Modifier.size(48.dp),
                        )
                        Spacer(modifier = Modifier.width(12.dp))
                        Column {
                            Text(
                                session.displayName,
                                style = MaterialTheme.typography.titleMedium,
                                fontWeight = FontWeight.Bold,
                            )
                            Text("@${session.userId}", color = Color(0xFF10B981), style = MaterialTheme.typography.bodySmall)
                        }
                    }
                    Text(session.email, style = MaterialTheme.typography.bodySmall)
                    Text(
                        "Profile: ${prefs.activeProfile}",
                        color = Color(0xFF38BDF8),
                        style = MaterialTheme.typography.labelMedium,
                    )
                }
                HorizontalDivider()
                Spacer(modifier = Modifier.height(8.dp))

                val navItems = listOf(
                    Triple(0, "Dashboard", Icons.Default.Home),
                    Triple(1, "Permissions", Icons.Default.Lock),
                    Triple(2, "Alarms & Sound Orb", Icons.Default.Notifications),
                    Triple(3, "Edit Profile & Accounts", Icons.Default.AccountCircle),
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
                            Spacer(modifier = Modifier.width(8.dp))
                            Column {
                                Text("Hey Chatbot", style = MaterialTheme.typography.titleMedium)
                                Text(
                                    "$status • ${prefs.activeProfile}",
                                    style = MaterialTheme.typography.labelSmall,
                                )
                            }
                        }
                    },
                    navigationIcon = {
                        IconButton(onClick = { scope.launch { drawerState.open() } }) {
                            Icon(Icons.Default.Menu, contentDescription = "Open side menu")
                        }
                    },
                )
            },
        ) { innerPadding ->
            Column(
                modifier = Modifier
                    .fillMaxSize()
                    .padding(innerPadding)
                    .padding(14.dp),
            ) {
                when (selectedSection) {
                    0 -> DashboardTab(
                        vault = vault,
                        status = status,
                        emergencyMuted = emergencyMuted,
                        meetings = meetings,
                        alerts = alerts,
                        onEmergencyMuteChanged = { muted ->
                            emergencyMuted = muted
                            if (muted) {
                                onDisconnectRequested()
                                onStopFloatingOrb()
                                status = "Muted (Privacy Kill Switch)"
                            } else {
                                status = "Idle"
                            }
                        },
                        onConnect = {
                            if (!emergencyMuted && vault.isConfigured()) {
                                onConnectRequested(
                                    vault.getWsUrl().orEmpty(),
                                    vault.getWsAuthToken().orEmpty(),
                                    { status = it },
                                    { alerts.add(0, it) },
                                    { list ->
                                        meetings.clear()
                                        meetings.addAll(list)
                                    },
                                )
                            } else {
                                selectedSection = 3
                            }
                        },
                        onDisconnect = onDisconnectRequested,
                        onLaunchTrustedUrl = onLaunchTrustedUrl,
                    )

                    1 -> PermissionsTab(
                        prefs = prefs,
                        micGranted = micGranted,
                        notifGranted = notifGranted,
                        exactAlarmGranted = exactAlarmGranted,
                        overlayGranted = overlayGranted,
                        batteryUnrestricted = batteryUnrestricted,
                        screenGrabGranted = screenGrabGranted,
                        onUpdatePrefs = { updated ->
                            prefs = updated
                            vault.savePreferences(updated)
                        },
                        onRequestMic = { micLauncher.launch(Manifest.permission.RECORD_AUDIO) },
                        onRequestNotif = {
                            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                                notifLauncher.launch(Manifest.permission.POST_NOTIFICATIONS)
                            }
                        },
                        onRequestExactAlarm = {
                            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
                                settingsRefreshLauncher.launch(
                                    Intent(Settings.ACTION_REQUEST_SCHEDULE_EXACT_ALARM).apply {
                                        data = Uri.parse("package:${context.packageName}")
                                    }
                                )
                            }
                        },
                        onRequestBatteryUnrestricted = {
                            settingsRefreshLauncher.launch(
                                Intent(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS).apply {
                                    data = Uri.parse("package:${context.packageName}")
                                }
                            )
                        },
                        onRequestOverlay = {
                            settingsRefreshLauncher.launch(
                                Intent(Settings.ACTION_MANAGE_OVERLAY_PERMISSION).apply {
                                    data = Uri.parse("package:${context.packageName}")
                                }
                            )
                        },
                        onRequestScreenGrab = {
                            val mgr = context.getSystemService(Context.MEDIA_PROJECTION_SERVICE) as MediaProjectionManager
                            screenCaptureLauncher.launch(mgr.createScreenCaptureIntent())
                        },
                        onOpenLogin = { selectedSection = 3 },
                    )

                    2 -> ProfilesAndAlarmsTab(
                        prefs = prefs,
                        overlayGranted = overlayGranted,
                        exactAlarmGranted = exactAlarmGranted,
                        onUpdatePrefs = { updated ->
                            prefs = updated
                            vault.savePreferences(updated)
                        },
                        onTestAlarm = { MeetingAlarmScheduler.scheduleTestAlarm(context, 5) },
                        onStartFloatingOrb = onStartFloatingOrb,
                        onStopFloatingOrb = onStopFloatingOrb,
                    )

                    3 -> ProfileAndAccountsTab(
                        session = session,
                        prefs = prefs,
                        vault = vault,
                        authRepo = authRepo,
                        onProfileSaved = { newSession, newPrefs ->
                            prefs = newPrefs
                            onSessionUpdated(newSession)
                        },
                        onLoggedOut = onLoggedOut,
                    )
                }
            }
        }
    }
}

@Composable
private fun DashboardTab(
    vault: SecureVault,
    status: String,
    emergencyMuted: Boolean,
    meetings: List<CalendarMeeting>,
    alerts: List<TriageAlert>,
    onEmergencyMuteChanged: (Boolean) -> Unit,
    onConnect: () -> Unit,
    onDisconnect: () -> Unit,
    onLaunchTrustedUrl: (String) -> Unit,
) {
    LazyColumn(verticalArrangement = Arrangement.spacedBy(10.dp)) {
        item {
            Card(modifier = Modifier.fillMaxWidth()) {
                Row(
                    modifier = Modifier.fillMaxWidth().padding(12.dp),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Text("Emergency Privacy Mic Mute ($status)")
                    Switch(checked = emergencyMuted, onCheckedChange = onEmergencyMuteChanged)
                }
            }
        }
        item {
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Button(
                    onClick = onConnect,
                    colors = ButtonDefaults.buttonColors(containerColor = Color(0xFF10B981)),
                ) {
                    Text(if (vault.isConfigured()) "Connect" else "Connect Email & Calendar")
                }
                OutlinedButton(onClick = onDisconnect) {
                    Text("Disconnect")
                }
            }
        }
        item { Text("Today's Meetings (Sleep-Wake Alarm Enabled)", style = MaterialTheme.typography.titleMedium) }
        items(meetings) { meeting ->
            Card(modifier = Modifier.fillMaxWidth()) {
                Column(modifier = Modifier.padding(12.dp)) {
                    Text(meeting.title, style = MaterialTheme.typography.titleSmall)
                    Text(meeting.startIso, style = MaterialTheme.typography.bodySmall)
                    meeting.meetingUrl?.let { url ->
                        Spacer(modifier = Modifier.height(6.dp))
                        Button(onClick = { onLaunchTrustedUrl(url) }) {
                            Text("Join Trusted Meeting")
                        }
                    }
                }
            }
        }
        item { Text("Email Triage Alerts", style = MaterialTheme.typography.titleMedium) }
        items(alerts) { alert ->
            Card(modifier = Modifier.fillMaxWidth()) {
                Column(modifier = Modifier.padding(12.dp)) {
                    Text(alert.category, style = MaterialTheme.typography.labelLarge)
                    Text(alert.summary, style = MaterialTheme.typography.bodyMedium)
                    Spacer(modifier = Modifier.height(6.dp))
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
private fun PermissionsTab(
    prefs: UserAlarmPreferences,
    micGranted: Boolean,
    notifGranted: Boolean,
    exactAlarmGranted: Boolean,
    overlayGranted: Boolean,
    batteryUnrestricted: Boolean,
    screenGrabGranted: Boolean,
    onUpdatePrefs: (UserAlarmPreferences) -> Unit,
    onRequestMic: () -> Unit,
    onRequestNotif: () -> Unit,
    onRequestExactAlarm: () -> Unit,
    onRequestBatteryUnrestricted: () -> Unit,
    onRequestOverlay: () -> Unit,
    onRequestScreenGrab: () -> Unit,
    onOpenLogin: () -> Unit,
) {
    LazyColumn(verticalArrangement = Arrangement.spacedBy(8.dp)) {
        item {
            Text(
                "Grant or deny permissions below. Exact Alarms + Unrestricted Battery allow meetings to ring and open even when your phone sleeps after 1 minute.",
                style = MaterialTheme.typography.bodySmall,
            )
        }
        item {
            PermissionToggleCard(
                title = "Google Calendar Access",
                description = "Sync today's meetings and schedule wake-up alarms",
                allowed = prefs.calendarAllowed,
                onToggle = { onUpdatePrefs(prefs.copy(calendarAllowed = it)) },
                onConfigure = onOpenLogin,
            )
        }
        item {
            PermissionToggleCard(
                title = "Gmail Email Triage Access",
                description = "Read urgent email alerts and prepare reply drafts",
                allowed = prefs.emailAllowed,
                onToggle = { onUpdatePrefs(prefs.copy(emailAllowed = it)) },
                onConfigure = onOpenLogin,
            )
        }
        item { PermissionActionCard("Microphone (Voice Live)", micGranted, onRequestMic) }
        item { PermissionActionCard("Notifications (Alarm & Urgent Mail)", notifGranted, onRequestNotif) }
        item { PermissionActionCard("Exact Alarms (Wake From Sleep)", exactAlarmGranted, onRequestExactAlarm) }
        item { PermissionActionCard("Unrestricted Battery (Doze Bypass)", batteryUnrestricted, onRequestBatteryUnrestricted) }
        item { PermissionActionCard("Floating Sound Orb (Display Over Apps)", overlayGranted, onRequestOverlay) }
        item { PermissionActionCard("Screen Grab (Ask AI About Current Screen)", screenGrabGranted, onRequestScreenGrab) }
    }
}

@Composable
private fun ProfilesAndAlarmsTab(
    prefs: UserAlarmPreferences,
    overlayGranted: Boolean,
    exactAlarmGranted: Boolean,
    onUpdatePrefs: (UserAlarmPreferences) -> Unit,
    onTestAlarm: () -> Unit,
    onStartFloatingOrb: () -> Unit,
    onStopFloatingOrb: () -> Unit,
) {
    LazyColumn(verticalArrangement = Arrangement.spacedBy(10.dp)) {
        item {
            Text("Active Profile", style = MaterialTheme.typography.titleMedium)
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                listOf("Internship & Placement", "Academic & Classes", "All Meetings").forEach { profile ->
                    FilterChip(
                        selected = prefs.activeProfile == profile,
                        onClick = { onUpdatePrefs(prefs.copy(activeProfile = profile)) },
                        label = { Text(profile) },
                    )
                }
            }
        }
        item {
            Text("Ring Alarm Before Meeting", style = MaterialTheme.typography.titleMedium)
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                listOf(1, 5, 10).forEach { mins ->
                    FilterChip(
                        selected = prefs.alarmLeadMinutes == mins,
                        onClick = { onUpdatePrefs(prefs.copy(alarmLeadMinutes = mins)) },
                        label = { Text("T - $mins min") },
                    )
                }
            }
        }
        item {
            Card(modifier = Modifier.fillMaxWidth()) {
                Row(
                    modifier = Modifier.fillMaxWidth().padding(12.dp),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Text("Auto-open meeting page after alarm")
                    Switch(
                        checked = prefs.autoOpenMeetingLink,
                        onCheckedChange = { onUpdatePrefs(prefs.copy(autoOpenMeetingLink = it)) },
                    )
                }
            }
        }
        item {
            Button(
                onClick = onTestAlarm,
                enabled = exactAlarmGranted,
                modifier = Modifier.fillMaxWidth(),
            ) {
                Text(
                    if (exactAlarmGranted) {
                        "Test 5s Sleep Alarm (Lock phone to verify)"
                    } else {
                        "Allow 'Exact Alarms' in Permissions first"
                    }
                )
            }
        }
        item {
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Button(
                    onClick = onStartFloatingOrb,
                    enabled = overlayGranted,
                    colors = ButtonDefaults.buttonColors(containerColor = Color(0xFF10B981)),
                ) {
                    Text("Start Floating Sound Orb")
                }
                OutlinedButton(onClick = onStopFloatingOrb) {
                    Text("Hide Orb")
                }
            }
        }
    }
}

@Composable
private fun ProfileAndAccountsTab(
    session: MobileUserSession,
    prefs: UserAlarmPreferences,
    vault: SecureVault,
    authRepo: AuthRepository,
    onProfileSaved: (MobileUserSession, UserAlarmPreferences) -> Unit,
    onLoggedOut: () -> Unit,
) {
    val scope = rememberCoroutineScope()
    var displayName by remember { mutableStateOf(session.displayName) }
    var activeProfile by remember { mutableStateOf(prefs.activeProfile) }
    var httpApiUrl by remember { mutableStateOf(vault.getHttpApiUrl().orEmpty()) }
    var wsUrl by remember { mutableStateOf(vault.getWsUrl().orEmpty()) }
    var wsToken by remember { mutableStateOf(vault.getWsAuthToken().orEmpty()) }
    var googleClientId by remember { mutableStateOf(vault.getGoogleClientId().orEmpty()) }
    var googleRefreshToken by remember { mutableStateOf(vault.getGoogleRefreshToken().orEmpty()) }
    var message by remember { mutableStateOf<String?>(null) }

    LazyColumn(verticalArrangement = Arrangement.spacedBy(10.dp)) {
        item {
            Text("Edit Profile & Email/Calendar Connection", style = MaterialTheme.typography.titleMedium)
            Text("User ID: @${session.userId} | Email: ${session.email}", style = MaterialTheme.typography.bodySmall)
        }
        if (message != null) {
            item {
                Card(colors = CardDefaults.cardColors(containerColor = Color(0xFF064E3B))) {
                    Text(message!!, modifier = Modifier.padding(10.dp), color = Color.White)
                }
            }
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
            OutlinedTextField(
                value = httpApiUrl,
                onValueChange = { httpApiUrl = it },
                label = { Text("Backend HTTP API URL (https://...)") },
                modifier = Modifier.fillMaxWidth(),
            )
        }
        item {
            OutlinedTextField(
                value = wsUrl,
                onValueChange = { wsUrl = it },
                label = { Text("Backend WebSocket URL (wss://...)") },
                modifier = Modifier.fillMaxWidth(),
            )
        }
        item {
            OutlinedTextField(
                value = wsToken,
                onValueChange = { wsToken = it },
                label = { Text("Client Auth Token") },
                visualTransformation = PasswordVisualTransformation(),
                modifier = Modifier.fillMaxWidth(),
            )
        }
        item {
            OutlinedTextField(
                value = googleClientId,
                onValueChange = { googleClientId = it },
                label = { Text("Google OAuth Client ID") },
                modifier = Modifier.fillMaxWidth(),
            )
        }
        item {
            OutlinedTextField(
                value = googleRefreshToken,
                onValueChange = { googleRefreshToken = it },
                label = { Text("Google Email & Calendar Refresh Token") },
                visualTransformation = PasswordVisualTransformation(),
                modifier = Modifier.fillMaxWidth(),
            )
        }
        item {
            Button(
                onClick = {
                    scope.launch {
                        if (httpApiUrl.isNotBlank()) vault.saveHttpApiUrl(httpApiUrl)
                        if (wsUrl.isNotBlank() && wsToken.isNotBlank() &&
                            googleClientId.isNotBlank() && googleRefreshToken.isNotBlank()
                        ) {
                            vault.saveUserConfig(wsUrl, wsToken, googleClientId, googleRefreshToken)
                        }
                        val updatedPrefs = prefs.copy(activeProfile = activeProfile.ifBlank { prefs.activeProfile })
                        val res = withContext(Dispatchers.IO) {
                            authRepo.updateProfile(displayName, updatedPrefs)
                        }
                        res.onSuccess { newSess ->
                            message = "Profile & accounts updated in Android Keystore."
                            onProfileSaved(newSess, updatedPrefs)
                        }.onFailure { err ->
                            message = err.message
                        }
                    }
                },
                modifier = Modifier.fillMaxWidth(),
            ) { Text("Update Profile & Save") }
        }
        item {
            OutlinedButton(
                onClick = onLoggedOut,
                modifier = Modifier.fillMaxWidth(),
            ) { Text("Logout") }
        }
    }
}

@Composable
private fun PermissionActionCard(
    title: String,
    granted: Boolean,
    onAllowClick: () -> Unit,
) {
    Card(modifier = Modifier.fillMaxWidth()) {
        Row(
            modifier = Modifier.fillMaxWidth().padding(12.dp),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Column(modifier = Modifier.weight(1f)) {
                Text(title, style = MaterialTheme.typography.titleSmall)
                Text(
                    if (granted) "Allowed" else "Not Allowed",
                    color = if (granted) Color(0xFF10B981) else Color(0xFFF59E0B),
                    style = MaterialTheme.typography.bodySmall,
                )
            }
            OutlinedButton(onClick = onAllowClick) {
                Text(if (granted) "Review" else "Allow")
            }
        }
    }
}

@Composable
private fun PermissionToggleCard(
    title: String,
    description: String,
    allowed: Boolean,
    onToggle: (Boolean) -> Unit,
    onConfigure: () -> Unit,
) {
    Card(modifier = Modifier.fillMaxWidth()) {
        Column(modifier = Modifier.fillMaxWidth().padding(12.dp)) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Column(modifier = Modifier.weight(1f)) {
                    Text(title, style = MaterialTheme.typography.titleSmall)
                    Text(description, style = MaterialTheme.typography.bodySmall)
                }
                Switch(checked = allowed, onCheckedChange = onToggle)
            }
            OutlinedButton(onClick = onConfigure) {
                Text("Connect Account")
            }
        }
    }
}

private fun isIgnoringBatteryOptimizations(context: Context): Boolean {
    val pm = context.getSystemService(Context.POWER_SERVICE) as PowerManager
    return pm.isIgnoringBatteryOptimizations(context.packageName)
}
