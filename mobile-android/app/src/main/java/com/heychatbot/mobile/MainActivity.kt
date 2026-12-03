package com.heychatbot.mobile

import android.content.Intent
import android.net.Uri
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Card
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Surface
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.darkColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.unit.dp
import com.heychatbot.mobile.network.AwsWebSocketClient
import com.heychatbot.mobile.network.CalendarMeeting
import com.heychatbot.mobile.network.TriageAlert
import com.heychatbot.mobile.security.SecureVault

class MainActivity : ComponentActivity() {

    private lateinit var vault: SecureVault
    private var wsClient: AwsWebSocketClient? = null

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        vault = SecureVault(this)

        setContent {
            MaterialTheme(colorScheme = darkColorScheme()) {
                Surface(modifier = Modifier.fillMaxSize()) {
                    HeyChatbotMobileScreen(
                        vault = vault,
                        onLaunchTrustedUrl = { url -> openTrustedUrl(url) },
                        onConnectRequested = { url, token, onStatus, onAlert, onMeetings ->
                            wsClient?.disconnect()
                            wsClient = AwsWebSocketClient(
                                onStatusChange = { status -> runOnUiThread { onStatus(status) } },
                                onTriageAlert = { alert -> runOnUiThread { onAlert(alert) } },
                                onCalendarSync = { meetings -> runOnUiThread { onMeetings(meetings) } },
                                onEphemeralGeminiToken = { _ -> /* Passed to Gemini Live audio session */ },
                            )
                            wsClient?.connect(url, token)
                        },
                        onDisconnectRequested = { wsClient?.disconnect() },
                    )
                }
            }
        }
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
private fun HeyChatbotMobileScreen(
    vault: SecureVault,
    onLaunchTrustedUrl: (String) -> Unit,
    onConnectRequested: (
        wsUrl: String,
        token: String,
        onStatus: (String) -> Unit,
        onAlert: (TriageAlert) -> Unit,
        onMeetings: (List<CalendarMeeting>) -> Unit,
    ) -> Unit,
    onDisconnectRequested: () -> Unit,
) {
    var showSetup by remember { mutableStateOf(!vault.isConfigured()) }
    var status by remember { mutableStateOf("Idle") }
    var emergencyMuted by remember { mutableStateOf(false) }

    var wsUrl by remember { mutableStateOf(vault.getWsUrl().orEmpty()) }
    var wsToken by remember { mutableStateOf(vault.getWsAuthToken().orEmpty()) }
    var googleClientId by remember { mutableStateOf(vault.getGoogleClientId().orEmpty()) }
    var googleRefreshToken by remember { mutableStateOf(vault.getGoogleRefreshToken().orEmpty()) }

    val alerts = remember { mutableStateListOf<TriageAlert>() }
    val meetings = remember { mutableStateListOf<CalendarMeeting>() }

    Column(
        modifier = Modifier
            .fillMaxSize()
            .padding(16.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Column {
                Text("Hey Chatbot Mobile", style = MaterialTheme.typography.headlineSmall)
                Text("Status: $status", style = MaterialTheme.typography.bodyMedium)
            }
            OutlinedButton(onClick = { showSetup = !showSetup }) {
                Text(if (showSetup) "Dashboard" else "Email & Calendar Setup")
            }
        }

        Card(modifier = Modifier.fillMaxWidth()) {
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(12.dp),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Text("Emergency Privacy Mic Mute")
                Switch(
                    checked = emergencyMuted,
                    onCheckedChange = { muted ->
                        emergencyMuted = muted
                        if (muted) {
                            onDisconnectRequested()
                            status = "Muted (Privacy Kill Switch)"
                        } else {
                            status = "Idle"
                        }
                    },
                )
            }
        }

        if (showSetup) {
            Text(
                "Enter your own Email & Calendar credentials (stored in Android Keystore). " +
                    "Shared Gemini AI is issued via server-side ephemeral tokens.",
                style = MaterialTheme.typography.bodySmall,
            )
            OutlinedTextField(
                value = wsUrl,
                onValueChange = { wsUrl = it },
                label = { Text("Backend WebSocket URL (wss://...)") },
                modifier = Modifier.fillMaxWidth(),
            )
            OutlinedTextField(
                value = wsToken,
                onValueChange = { wsToken = it },
                label = { Text("Your Backend Client Auth Token") },
                visualTransformation = PasswordVisualTransformation(),
                modifier = Modifier.fillMaxWidth(),
            )
            OutlinedTextField(
                value = googleClientId,
                onValueChange = { googleClientId = it },
                label = { Text("Your Google OAuth Client ID") },
                modifier = Modifier.fillMaxWidth(),
            )
            OutlinedTextField(
                value = googleRefreshToken,
                onValueChange = { googleRefreshToken = it },
                label = { Text("Your Google Email & Calendar Refresh Token") },
                visualTransformation = PasswordVisualTransformation(),
                modifier = Modifier.fillMaxWidth(),
            )
            Button(
                onClick = {
                    if (wsUrl.isNotBlank() && wsToken.isNotBlank() &&
                        googleClientId.isNotBlank() && googleRefreshToken.isNotBlank()
                    ) {
                        vault.saveUserConfig(wsUrl, wsToken, googleClientId, googleRefreshToken)
                        showSetup = false
                        if (!emergencyMuted) {
                            onConnectRequested(
                                wsUrl.trim(),
                                wsToken.trim(),
                                { status = it },
                                { alerts.add(0, it) },
                                { list ->
                                    meetings.clear()
                                    meetings.addAll(list)
                                },
                            )
                        }
                    }
                },
                modifier = Modifier.fillMaxWidth(),
            ) {
                Text("Save to Android Keystore & Connect")
            }
        } else {
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Button(
                    onClick = {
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
                        }
                    },
                    colors = ButtonDefaults.buttonColors(containerColor = Color(0xFF10B981)),
                ) {
                    Text("Connect")
                }
                OutlinedButton(onClick = onDisconnectRequested) {
                    Text("Disconnect")
                }
            }

            LazyColumn(
                modifier = Modifier.fillMaxSize(),
                verticalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                item {
                    Text("Today's Meetings", style = MaterialTheme.typography.titleMedium)
                }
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

                item {
                    Spacer(modifier = Modifier.height(8.dp))
                    Text("Email Triage Alerts", style = MaterialTheme.typography.titleMedium)
                }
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
    }
}
