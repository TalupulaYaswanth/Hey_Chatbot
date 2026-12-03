package com.heychatbot.mobile.alarms

import android.app.AlarmManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.os.Build
import com.heychatbot.mobile.network.AwsWebSocketClient
import com.heychatbot.mobile.network.CalendarMeeting
import com.heychatbot.mobile.security.SecureVault
import org.json.JSONArray
import org.json.JSONObject
import java.time.OffsetDateTime

/**
 * Schedules exact wake-up meeting alarms using AlarmManager.setAlarmClock
 * so alarms ring reliably even when the phone enters deep sleep / Doze after 1 minute.
 */
object MeetingAlarmScheduler {

    const val ACTION_MEETING_ALARM = "com.heychatbot.mobile.ACTION_MEETING_ALARM"
    const val EXTRA_EVENT_ID = "extra_event_id"
    const val EXTRA_TITLE = "extra_title"
    const val EXTRA_MEETING_URL = "extra_meeting_url"
    const val EXTRA_AUTO_OPEN = "extra_auto_open"
    const val EXTRA_PROFILE = "extra_profile"

    fun canScheduleExactAlarms(context: Context): Boolean {
        val alarmManager = context.getSystemService(Context.ALARM_SERVICE) as AlarmManager
        return if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
            alarmManager.canScheduleExactAlarms()
        } else {
            true
        }
    }

    fun computeTriggerEpochMillis(
        startIso: String,
        leadMinutes: Int,
        nowMillis: Long = System.currentTimeMillis(),
    ): Long? {
        val startMillis = runCatching {
            OffsetDateTime.parse(startIso).toInstant().toEpochMilli()
        }.getOrNull() ?: return null

        if (startMillis <= nowMillis) return null
        val triggerMillis = startMillis - (leadMinutes.coerceIn(1, 30) * 60_000L)
        return maxOf(triggerMillis, nowMillis + 2_000L)
    }

    fun scheduleMeetings(context: Context, meetings: List<CalendarMeeting>) {
        val vault = SecureVault(context)
        val prefs = vault.getPreferences()
        if (!prefs.alarmsAllowed || !prefs.calendarAllowed) return
        if (!canScheduleExactAlarms(context)) return

        val alarmManager = context.getSystemService(Context.ALARM_SERVICE) as AlarmManager
        val persisted = JSONArray()

        for (meeting in meetings) {
            val triggerMillis = computeTriggerEpochMillis(
                startIso = meeting.startIso,
                leadMinutes = prefs.alarmLeadMinutes,
            ) ?: continue

            val safeUrl = meeting.meetingUrl?.takeIf {
                AwsWebSocketClient.isTrustedMeetingOrMailUrl(it)
            }

            scheduleExactAlarm(
                context = context,
                alarmManager = alarmManager,
                eventId = meeting.eventId,
                title = meeting.title,
                meetingUrl = safeUrl,
                triggerMillis = triggerMillis,
                autoOpen = prefs.autoOpenMeetingLink,
                profile = prefs.activeProfile,
            )

            persisted.put(
                JSONObject()
                    .put("eventId", meeting.eventId)
                    .put("title", meeting.title)
                    .put("startIso", meeting.startIso)
                    .put("meetingUrl", safeUrl.orEmpty())
            )
        }
        vault.saveScheduledMeetingsJson(persisted.toString())
    }

    fun scheduleTestAlarm(context: Context, delaySeconds: Int = 5) {
        val vault = SecureVault(context)
        val prefs = vault.getPreferences()
        if (!canScheduleExactAlarms(context)) return
        val alarmManager = context.getSystemService(Context.ALARM_SERVICE) as AlarmManager
        scheduleExactAlarm(
            context = context,
            alarmManager = alarmManager,
            eventId = "test-alarm-${System.currentTimeMillis()}",
            title = "Test Sleep Wakeup Meeting",
            meetingUrl = "https://meet.google.com",
            triggerMillis = System.currentTimeMillis() + (delaySeconds * 1000L),
            autoOpen = prefs.autoOpenMeetingLink,
            profile = prefs.activeProfile,
        )
    }

    fun reschedulePersistedAlarms(context: Context) {
        val vault = SecureVault(context)
        val raw = vault.getScheduledMeetingsJson() ?: return
        val arr = runCatching { JSONArray(raw) }.getOrNull() ?: return
        val list = buildList {
            for (i in 0 until arr.length()) {
                val obj = arr.optJSONObject(i) ?: continue
                add(
                    CalendarMeeting(
                        eventId = obj.optString("eventId"),
                        title = obj.optString("title"),
                        startIso = obj.optString("startIso"),
                        meetingUrl = obj.optString("meetingUrl").takeIf { it.isNotBlank() },
                    )
                )
            }
        }
        scheduleMeetings(context, list)
    }

    private fun scheduleExactAlarm(
        context: Context,
        alarmManager: AlarmManager,
        eventId: String,
        title: String,
        meetingUrl: String?,
        triggerMillis: Long,
        autoOpen: Boolean,
        profile: String,
    ) {
        val receiverIntent = Intent(context, MeetingAlarmReceiver::class.java).apply {
            action = ACTION_MEETING_ALARM
            putExtra(EXTRA_EVENT_ID, eventId)
            putExtra(EXTRA_TITLE, title)
            putExtra(EXTRA_MEETING_URL, meetingUrl.orEmpty())
            putExtra(EXTRA_AUTO_OPEN, autoOpen)
            putExtra(EXTRA_PROFILE, profile)
        }
        val requestCode = eventId.hashCode()
        val alarmPendingIntent = PendingIntent.getBroadcast(
            context,
            requestCode,
            receiverIntent,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )

        val showIntent = PendingIntent.getActivity(
            context,
            requestCode,
            Intent(context, MeetingAlarmActivity::class.java).apply {
                putExtra(EXTRA_TITLE, title)
                putExtra(EXTRA_MEETING_URL, meetingUrl.orEmpty())
                putExtra(EXTRA_PROFILE, profile)
            },
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )

        // setAlarmClock wakes the device reliably even from deep sleep / Doze mode
        val info = AlarmManager.AlarmClockInfo(triggerMillis, showIntent)
        alarmManager.setAlarmClock(info, alarmPendingIntent)
    }
}
