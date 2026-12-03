package com.heychatbot.mobile.alarms

import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.media.AudioAttributes
import android.media.MediaPlayer
import android.media.RingtoneManager
import android.os.Build
import android.os.IBinder
import android.os.PowerManager
import androidx.core.app.NotificationCompat

/**
 * Foreground mediaPlayback service that rings the system alarm tone and fires a
 * full-screen intent to wake the locked/sleeping phone screen.
 */
class MeetingAlarmService : Service() {

    private var mediaPlayer: MediaPlayer? = null
    private var wakeLock: PowerManager.WakeLock? = null

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (intent?.action == ACTION_STOP_ALARM) {
            stopAlarmAndSelf()
            return START_NOT_STICKY
        }

        val title = intent?.getStringExtra(MeetingAlarmScheduler.EXTRA_TITLE) ?: "Upcoming Meeting"
        val meetingUrl = intent?.getStringExtra(MeetingAlarmScheduler.EXTRA_MEETING_URL).orEmpty()
        val autoOpen = intent?.getBooleanExtra(MeetingAlarmScheduler.EXTRA_AUTO_OPEN, true) ?: true
        val profile = intent?.getStringExtra(MeetingAlarmScheduler.EXTRA_PROFILE) ?: "Default"

        acquireWakeLock()
        ensureChannel()

        val fullScreenIntent = Intent(this, MeetingAlarmActivity::class.java).apply {
            addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP)
            putExtra(MeetingAlarmScheduler.EXTRA_TITLE, title)
            putExtra(MeetingAlarmScheduler.EXTRA_MEETING_URL, meetingUrl)
            putExtra(MeetingAlarmScheduler.EXTRA_AUTO_OPEN, autoOpen)
            putExtra(MeetingAlarmScheduler.EXTRA_PROFILE, profile)
        }
        val fullScreenPendingIntent = PendingIntent.getActivity(
            this,
            2001,
            fullScreenIntent,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )

        val stopIntent = Intent(this, MeetingAlarmService::class.java).apply {
            action = ACTION_STOP_ALARM
        }
        val stopPendingIntent = PendingIntent.getService(
            this,
            2002,
            stopIntent,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )

        val notification = NotificationCompat.Builder(this, CHANNEL_ID)
            .setSmallIcon(android.R.drawable.ic_lock_idle_alarm)
            .setContentTitle("Hey Chatbot Alarm ($profile)")
            .setContentText(title)
            .setPriority(NotificationCompat.PRIORITY_MAX)
            .setCategory(NotificationCompat.CATEGORY_ALARM)
            .setOngoing(true)
            .setFullScreenIntent(fullScreenPendingIntent, true)
            .addAction(android.R.drawable.ic_menu_close_clear_cancel, "Dismiss", stopPendingIntent)
            .build()

        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            startForeground(
                NOTIFICATION_ID,
                notification,
                ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PLAYBACK,
            )
        } else {
            startForeground(NOTIFICATION_ID, notification)
        }

        startAlarmSound()
        startActivity(fullScreenIntent)
        return START_NOT_STICKY
    }

    private fun acquireWakeLock() {
        val pm = getSystemService(Context.POWER_SERVICE) as PowerManager
        @Suppress("DEPRECATION")
        wakeLock = pm.newWakeLock(
            PowerManager.SCREEN_BRIGHT_WAKE_LOCK or PowerManager.ACQUIRE_CAUSES_WAKEUP,
            "HeyChatbot:AlarmScreenWake",
        ).apply {
            acquire(60_000L)
        }
    }

    private fun startAlarmSound() {
        runCatching {
            mediaPlayer?.release()
            val alarmUri = RingtoneManager.getDefaultUri(RingtoneManager.TYPE_ALARM)
                ?: RingtoneManager.getDefaultUri(RingtoneManager.TYPE_NOTIFICATION)
            mediaPlayer = MediaPlayer().apply {
                setDataSource(applicationContext, alarmUri)
                setAudioAttributes(
                    AudioAttributes.Builder()
                        .setUsage(AudioAttributes.USAGE_ALARM)
                        .setContentType(AudioAttributes.CONTENT_TYPE_SONIFICATION)
                        .build()
                )
                isLooping = true
                prepare()
                start()
            }
        }
    }

    private fun stopAlarmAndSelf() {
        runCatching {
            mediaPlayer?.stop()
            mediaPlayer?.release()
        }
        mediaPlayer = null
        wakeLock?.let { if (it.isHeld) it.release() }
        wakeLock = null
        stopForeground(STOP_FOREGROUND_REMOVE)
        stopSelf()
    }

    override fun onDestroy() {
        runCatching {
            mediaPlayer?.stop()
            mediaPlayer?.release()
        }
        wakeLock?.let { if (it.isHeld) it.release() }
        super.onDestroy()
    }

    private fun ensureChannel() {
        val mgr = getSystemService(NotificationManager::class.java)
        val channel = NotificationChannel(
            CHANNEL_ID,
            "Meeting Wakeup Alarms",
            NotificationManager.IMPORTANCE_HIGH,
        ).apply {
            description = "Exact alarms that wake the phone and launch verified meeting links"
            lockscreenVisibility = NotificationCompat.VISIBILITY_PUBLIC
        }
        mgr.createNotificationChannel(channel)
    }

    companion object {
        const val ACTION_STOP_ALARM = "com.heychatbot.mobile.ACTION_STOP_ALARM"
        private const val CHANNEL_ID = "heychatbot_meeting_alarms"
        private const val NOTIFICATION_ID = 4101
    }
}
