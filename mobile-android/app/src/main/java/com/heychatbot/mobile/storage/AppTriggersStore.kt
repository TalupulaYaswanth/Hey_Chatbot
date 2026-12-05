package com.heychatbot.mobile.storage

import android.content.ContentValues
import android.content.Context
import android.content.Intent
import android.database.sqlite.SQLiteDatabase
import android.database.sqlite.SQLiteOpenHelper
import android.net.Uri
import com.heychatbot.mobile.alarms.MeetingAlarmScheduler
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.net.URI
import java.util.UUID

data class InstalledAppInfo(
    val appName: String,
    val packageName: String,
)

data class LocalTrigger(
    val triggerId: String,
    val userId: String,
    val kind: String, // "LINK" or "APP"
    val title: String,
    val targetUrl: String = "",
    val appName: String = "",
    val packageName: String = "",
    val actionMode: String = "OPEN_NOW", // "OPEN_NOW", "OPEN_WITH_ALARM", "VOICE_ANNOUNCE"
    val triggerPhrase: String = "",
    val createdAt: Long = 0L,
)

/**
 * Stores device-local Link Triggers and Installed App Triggers in SQLite + JSON
 * under context.filesDir/triggers/<userId>.json (zero server storage).
 */
class AppTriggersStore(private val context: Context) :
    SQLiteOpenHelper(context.applicationContext, "heychatbot_triggers.db", null, 1) {

    override fun onCreate(db: SQLiteDatabase) {
        db.execSQL(
            """
            CREATE TABLE IF NOT EXISTS triggers (
                trigger_id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL,
                kind TEXT NOT NULL,
                title TEXT NOT NULL,
                target_url TEXT NOT NULL,
                app_name TEXT NOT NULL,
                package_name TEXT NOT NULL,
                action_mode TEXT NOT NULL,
                trigger_phrase TEXT NOT NULL,
                created_at INTEGER NOT NULL
            )
            """.trimIndent()
        )
    }

    override fun onUpgrade(db: SQLiteDatabase, oldVersion: Int, newVersion: Int) = Unit

    private fun exportUserJson(userId: String, items: List<LocalTrigger>) {
        val safeUid = userId.replace(Regex("[^a-zA-Z0-9_.-]"), "_").ifBlank { "default" }
        val dir = File(context.filesDir, "triggers").apply { mkdirs() }
        val arr = JSONArray()
        for (item in items) {
            arr.put(
                JSONObject()
                    .put("triggerId", item.triggerId)
                    .put("userId", item.userId)
                    .put("kind", item.kind)
                    .put("title", item.title)
                    .put("targetUrl", item.targetUrl)
                    .put("appName", item.appName)
                    .put("packageName", item.packageName)
                    .put("actionMode", item.actionMode)
                    .put("triggerPhrase", item.triggerPhrase)
                    .put("createdAt", item.createdAt)
            )
        }
        File(dir, "$safeUid.json").writeText(arr.toString(2))
    }

    fun addLinkTrigger(
        userId: String,
        title: String,
        url: String,
        actionMode: String = "OPEN_NOW",
        triggerPhrase: String = "",
    ): LocalTrigger {
        val cleanUrl = url.trim()
        require(isSafeHttpsTriggerUrl(cleanUrl)) { "Enter a valid https:// link" }
        val rec = LocalTrigger(
            triggerId = "trg_${System.currentTimeMillis() / 1000}_${UUID.randomUUID().toString().take(6)}",
            userId = userId,
            kind = "LINK",
            title = title.trim().ifBlank { URI(cleanUrl).host ?: "Meeting Link" }.take(80),
            targetUrl = cleanUrl,
            actionMode = actionMode,
            triggerPhrase = triggerPhrase.trim(),
            createdAt = System.currentTimeMillis() / 1000L,
        )
        insertRecord(rec)
        return rec
    }

    fun addAppTrigger(
        userId: String,
        title: String,
        appName: String,
        packageName: String,
        actionMode: String = "OPEN_NOW",
        triggerPhrase: String = "",
    ): LocalTrigger {
        require(packageName.isNotBlank()) { "Select an installed app first" }
        val rec = LocalTrigger(
            triggerId = "trg_${System.currentTimeMillis() / 1000}_${UUID.randomUUID().toString().take(6)}",
            userId = userId,
            kind = "APP",
            title = title.trim().ifBlank { appName.trim() }.take(80),
            appName = appName.trim(),
            packageName = packageName.trim(),
            actionMode = actionMode,
            triggerPhrase = triggerPhrase.trim(),
            createdAt = System.currentTimeMillis() / 1000L,
        )
        insertRecord(rec)
        return rec
    }

    private fun insertRecord(rec: LocalTrigger) {
        val cv = ContentValues().apply {
            put("trigger_id", rec.triggerId)
            put("user_id", rec.userId)
            put("kind", rec.kind)
            put("title", rec.title)
            put("target_url", rec.targetUrl)
            put("app_name", rec.appName)
            put("package_name", rec.packageName)
            put("action_mode", rec.actionMode)
            put("trigger_phrase", rec.triggerPhrase)
            put("created_at", rec.createdAt)
        }
        writableDatabase.insertOrThrow("triggers", null, cv)
        exportUserJson(rec.userId, listTriggers(rec.userId))
    }

    fun listTriggers(userId: String): List<LocalTrigger> {
        val items = mutableListOf<LocalTrigger>()
        readableDatabase.rawQuery(
            """
            SELECT trigger_id, user_id, kind, title, target_url, app_name, package_name, action_mode, trigger_phrase, created_at
            FROM triggers
            WHERE user_id = ?
            ORDER BY created_at DESC
            """.trimIndent(),
            arrayOf(userId),
        ).use { c ->
            while (c.moveToNext()) {
                items.add(
                    LocalTrigger(
                        triggerId = c.getString(0),
                        userId = c.getString(1),
                        kind = c.getString(2),
                        title = c.getString(3),
                        targetUrl = c.getString(4),
                        appName = c.getString(5),
                        packageName = c.getString(6),
                        actionMode = c.getString(7),
                        triggerPhrase = c.getString(8),
                        createdAt = c.getLong(9),
                    )
                )
            }
        }
        return items
    }

    fun deleteTrigger(userId: String, triggerId: String) {
        writableDatabase.delete("triggers", "trigger_id = ? AND user_id = ?", arrayOf(triggerId, userId))
        exportUserJson(userId, listTriggers(userId))
    }

    fun findMatchingTrigger(userId: String, query: String): LocalTrigger? {
        val lower = query.lowercase()
        return listTriggers(userId).firstOrNull { trig ->
            val phraseMatch = trig.triggerPhrase.isNotBlank() && lower.contains(trig.triggerPhrase.lowercase())
            val titleMatch = trig.title.length >= 3 && lower.contains(trig.title.lowercase())
            val appMatch = trig.appName.length >= 3 && lower.contains(trig.appName.lowercase())
            phraseMatch || titleMatch || appMatch
        }
    }

    fun executeTrigger(trigger: LocalTrigger, onSpeak: ((String) -> Unit)? = null): String {
        if (trigger.actionMode == "OPEN_WITH_ALARM") {
            MeetingAlarmScheduler.scheduleTestAlarm(context, 5)
        }
        if (trigger.actionMode == "VOICE_ANNOUNCE") {
            onSpeak?.invoke("Triggering ${trigger.title}")
        }
        return if (trigger.kind == "LINK") {
            if (!isSafeHttpsTriggerUrl(trigger.targetUrl)) {
                "Blocked unsafe URL"
            } else {
                val intent = Intent(Intent.ACTION_VIEW, Uri.parse(trigger.targetUrl)).apply {
                    addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                }
                context.startActivity(intent)
                "Opened link: ${trigger.title}"
            }
        } else {
            val launch = context.packageManager.getLaunchIntentForPackage(trigger.packageName)?.apply {
                addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            }
            if (launch != null) {
                context.startActivity(launch)
                "Launched app: ${trigger.appName}"
            } else {
                "App not launchable: ${trigger.appName}"
            }
        }
    }

    companion object {
        fun isSafeHttpsTriggerUrl(candidate: String): Boolean {
            val trimmed = candidate.trim()
            val parsed = runCatching { URI(trimmed) }.getOrNull() ?: return false
            if (!"https".equals(parsed.scheme, ignoreCase = true)) return false
            if (!parsed.userInfo.isNullOrBlank()) return false
            val host = parsed.host?.lowercase() ?: return false
            if (host == "localhost" || host.matches(Regex("^\\d+\\.\\d+\\.\\d+\\.\\d+$"))) return false
            return host.contains(".")
        }

        fun loadInstalledLaunchableApps(context: Context): List<InstalledAppInfo> {
            val pm = context.packageManager
            val mainIntent = Intent(Intent.ACTION_MAIN, null).addCategory(Intent.CATEGORY_LAUNCHER)
            val resolved = pm.queryIntentActivities(mainIntent, 0)
            val selfPkg = context.packageName
            return resolved
                .mapNotNull { info ->
                    val pkg = info.activityInfo?.packageName ?: return@mapNotNull null
                    if (pkg == selfPkg) return@mapNotNull null
                    val label = info.loadLabel(pm)?.toString()?.trim().orEmpty().ifBlank { pkg }
                    InstalledAppInfo(appName = label, packageName = pkg)
                }
                .distinctBy { it.packageName }
                .sortedBy { it.appName.lowercase() }
        }
    }
}
