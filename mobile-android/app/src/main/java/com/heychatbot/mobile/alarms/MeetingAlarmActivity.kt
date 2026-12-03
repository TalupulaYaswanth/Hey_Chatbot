package com.heychatbot.mobile.alarms

import android.app.KeyguardManager
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.darkColorScheme
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.unit.dp
import com.heychatbot.mobile.network.AwsWebSocketClient

/**
 * Full-screen lock-screen wakeup UI shown when a meeting alarm rings.
 * Opens verified meeting URLs (meet.google.com, zoom.us, teams.microsoft.com).
 */
class MeetingAlarmActivity : ComponentActivity() {

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)

        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O_MR1) {
            setShowWhenLocked(true)
            setTurnScreenOn(true)
            val km = getSystemService(KeyguardManager::class.java)
            km?.requestDismissKeyguard(this, null)
        }

        val title = intent.getStringExtra(MeetingAlarmScheduler.EXTRA_TITLE) ?: "Meeting Starting"
        val meetingUrl = intent.getStringExtra(MeetingAlarmScheduler.EXTRA_MEETING_URL).orEmpty()
        val autoOpen = intent.getBooleanExtra(MeetingAlarmScheduler.EXTRA_AUTO_OPEN, true)
        val profile = intent.getStringExtra(MeetingAlarmScheduler.EXTRA_PROFILE) ?: "Default"
        val trustedUrl = meetingUrl.takeIf { AwsWebSocketClient.isTrustedMeetingOrMailUrl(it) }

        setContent {
            MaterialTheme(colorScheme = darkColorScheme()) {
                Surface(modifier = Modifier.fillMaxSize()) {
                    Column(
                        modifier = Modifier
                            .fillMaxSize()
                            .padding(24.dp),
                        verticalArrangement = Arrangement.Center,
                        horizontalAlignment = Alignment.CenterHorizontally,
                    ) {
                        Text("Hey Chatbot Alarm ($profile)", style = MaterialTheme.typography.titleMedium)
                        Spacer(modifier = Modifier.height(12.dp))
                        Text(title, style = MaterialTheme.typography.headlineMedium)
                        Spacer(modifier = Modifier.height(12.dp))
                        Text(
                            trustedUrl ?: "No verified meeting link attached.",
                            style = MaterialTheme.typography.bodyMedium,
                        )
                        Spacer(modifier = Modifier.height(28.dp))

                        if (trustedUrl != null) {
                            Button(
                                onClick = {
                                    stopAlarmService()
                                    openTrustedMeeting(trustedUrl)
                                    finish()
                                },
                                colors = ButtonDefaults.buttonColors(containerColor = Color(0xFF10B981)),
                                modifier = Modifier.fillMaxWidth(),
                            ) {
                                Text("Stop Alarm & Open Meeting")
                            }
                            Spacer(modifier = Modifier.height(12.dp))
                        }

                        OutlinedButton(
                            onClick = {
                                stopAlarmService()
                                finish()
                            },
                            modifier = Modifier.fillMaxWidth(),
                        ) {
                            Text("Dismiss Alarm")
                        }
                    }
                }
            }
        }

        if (autoOpen && trustedUrl != null) {
            openTrustedMeeting(trustedUrl)
        }
    }

    private fun stopAlarmService() {
        startService(
            Intent(this, MeetingAlarmService::class.java).apply {
                action = MeetingAlarmService.ACTION_STOP_ALARM
            }
        )
    }

    private fun openTrustedMeeting(url: String) {
        if (!AwsWebSocketClient.isTrustedMeetingOrMailUrl(url)) return
        startActivity(
            Intent(Intent.ACTION_VIEW, Uri.parse(url)).apply {
                addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            }
        )
    }
}
