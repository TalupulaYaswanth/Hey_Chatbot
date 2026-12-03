package com.heychatbot.mobile.alarms

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.os.PowerManager
import androidx.core.content.ContextCompat

/**
 * Receives exact AlarmManager wakeups (even while phone is asleep) and
 * re-schedules saved alarms after device reboot.
 */
class MeetingAlarmReceiver : BroadcastReceiver() {

    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action == Intent.ACTION_BOOT_COMPLETED) {
            MeetingAlarmScheduler.reschedulePersistedAlarms(context)
            return
        }

        if (intent.action != MeetingAlarmScheduler.ACTION_MEETING_ALARM) return

        // Acquire brief partial wake lock until MeetingAlarmService starts in foreground
        val pm = context.getSystemService(Context.POWER_SERVICE) as PowerManager
        val wakeLock = pm.newWakeLock(
            PowerManager.PARTIAL_WAKE_LOCK,
            "HeyChatbot:AlarmReceiverWakeLock",
        )
        wakeLock.acquire(10_000L)

        val serviceIntent = Intent(context, MeetingAlarmService::class.java).apply {
            putExtras(intent)
        }
        ContextCompat.startForegroundService(context, serviceIntent)
    }
}
