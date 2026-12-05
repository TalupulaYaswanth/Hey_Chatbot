package com.heychatbot.mobile.storage

import android.content.ContentValues
import android.content.Context
import android.database.sqlite.SQLiteDatabase
import android.database.sqlite.SQLiteOpenHelper
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.time.Instant
import java.time.LocalDate
import java.time.ZoneOffset
import java.util.UUID

data class DiscussionMessage(
    val role: String,
    val text: String,
    val tsIso: String,
)

data class DiscussionRecord(
    val discussionId: String,
    val userId: String,
    val title: String,
    val category: String,
    val messages: List<DiscussionMessage>,
    val createdAt: Long,
    val updatedAt: Long,
    val filePath: String,
)

data class DiscussionAnalytics(
    val totalDiscussions: Int,
    val totalMessages: Int,
    val byCategory: Map<String, Int>,
    val last7Days: Map<String, Int>,
    val storageDir: String,
)

/**
 * Local discussion storage for Android (SQLite + per-discussion JSON & Markdown
 * files in context.filesDir/discussions/<userId>/).
 */
class DiscussionsStore(private val context: Context) :
    SQLiteOpenHelper(context.applicationContext, "heychatbot_discussions.db", null, 1) {

    override fun onCreate(db: SQLiteDatabase) {
        db.execSQL(
            """
            CREATE TABLE IF NOT EXISTS discussions (
                discussion_id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL,
                title TEXT NOT NULL,
                category TEXT NOT NULL,
                messages_json TEXT NOT NULL,
                created_at INTEGER NOT NULL,
                updated_at INTEGER NOT NULL,
                file_path TEXT NOT NULL
            )
            """.trimIndent()
        )
    }

    override fun onUpgrade(db: SQLiteDatabase, oldVersion: Int, newVersion: Int) = Unit

    fun userDiscussionsDir(userId: String): File {
        val safeUid = userId.replace(Regex("[^a-zA-Z0-9_.-]"), "_").ifBlank { "default" }
        return File(context.filesDir, "discussions/$safeUid").apply { mkdirs() }
    }

    fun createDiscussion(
        userId: String,
        title: String,
        category: String,
        initialMessage: String = "",
    ): DiscussionRecord {
        val now = System.currentTimeMillis() / 1000L
        val cleanCat = if (category in CATEGORIES) category else "GENERAL"
        val id = "disc_${now}_${UUID.randomUUID().toString().take(6)}"
        val msgs = if (initialMessage.isNotBlank()) {
            listOf(
                DiscussionMessage(
                    role = "user",
                    text = initialMessage.trim(),
                    tsIso = Instant.ofEpochSecond(now).toString(),
                )
            )
        } else {
            emptyList()
        }

        val draft = DiscussionRecord(
            discussionId = id,
            userId = userId,
            title = title.trim().ifBlank { "Untitled Discussion" }.take(120),
            category = cleanCat,
            messages = msgs,
            createdAt = now,
            updatedAt = now,
            filePath = "",
        )
        val savedPath = writeLocalFiles(draft).absolutePath
        val finalRec = draft.copy(filePath = savedPath)

        val cv = ContentValues().apply {
            put("discussion_id", finalRec.discussionId)
            put("user_id", finalRec.userId)
            put("title", finalRec.title)
            put("category", finalRec.category)
            put("messages_json", encodeMessages(finalRec.messages))
            put("created_at", finalRec.createdAt)
            put("updated_at", finalRec.updatedAt)
            put("file_path", finalRec.filePath)
        }
        writableDatabase.insertOrThrow("discussions", null, cv)
        return finalRec
    }

    fun appendMessage(discussionId: String, role: String, text: String): DiscussionRecord? {
        val existing = getDiscussion(discussionId) ?: return null
        val now = System.currentTimeMillis() / 1000L
        val cleanText = text.trim()
        if (cleanText.isEmpty()) return existing
        val updatedMsgs = existing.messages + DiscussionMessage(
            role = role,
            text = cleanText,
            tsIso = Instant.ofEpochSecond(now).toString(),
        )
        val updatedDraft = existing.copy(messages = updatedMsgs, updatedAt = now)
        val savedPath = writeLocalFiles(updatedDraft).absolutePath
        val finalRec = updatedDraft.copy(filePath = savedPath)
        val cv = ContentValues().apply {
            put("messages_json", encodeMessages(finalRec.messages))
            put("updated_at", finalRec.updatedAt)
            put("file_path", finalRec.filePath)
        }
        writableDatabase.update("discussions", cv, "discussion_id = ?", arrayOf(discussionId))
        return finalRec
    }

    fun getDiscussion(discussionId: String): DiscussionRecord? {
        readableDatabase.rawQuery(
            """
            SELECT discussion_id, user_id, title, category, messages_json, created_at, updated_at, file_path
            FROM discussions
            WHERE discussion_id = ?
            """.trimIndent(),
            arrayOf(discussionId),
        ).use { cursor ->
            if (!cursor.moveToFirst()) return null
            return DiscussionRecord(
                discussionId = cursor.getString(0),
                userId = cursor.getString(1),
                title = cursor.getString(2),
                category = cursor.getString(3),
                messages = decodeMessages(cursor.getString(4)),
                createdAt = cursor.getLong(5),
                updatedAt = cursor.getLong(6),
                filePath = cursor.getString(7),
            )
        }
    }

    fun getOrCreateChatThread(userId: String): DiscussionRecord {
        val existing = listDiscussions(userId).firstOrNull { it.title == "AI Co-Pilot Chat" }
        return existing ?: createDiscussion(
            userId = userId,
            title = "AI Co-Pilot Chat",
            category = "GENERAL",
            initialMessage = "",
        )
    }

    fun buildLocalContextSummary(userId: String, maxItems: Int = 6): String {
        val records = listDiscussions(userId).take(maxItems)
        if (records.isEmpty()) return ""
        return buildString {
            for (rec in records) {
                val snippet = rec.messages.takeLast(2).joinToString(" | ") { "${it.role}: ${it.text.take(120)}" }
                appendLine("- [${rec.category}] ${rec.title}: $snippet")
            }
        }.trim()
    }

    fun listDiscussions(userId: String): List<DiscussionRecord> {
        val items = mutableListOf<DiscussionRecord>()
        readableDatabase.rawQuery(
            """
            SELECT discussion_id, user_id, title, category, messages_json, created_at, updated_at, file_path
            FROM discussions
            WHERE user_id = ?
            ORDER BY updated_at DESC
            """.trimIndent(),
            arrayOf(userId),
        ).use { cursor ->
            while (cursor.moveToNext()) {
                items.add(
                    DiscussionRecord(
                        discussionId = cursor.getString(0),
                        userId = cursor.getString(1),
                        title = cursor.getString(2),
                        category = cursor.getString(3),
                        messages = decodeMessages(cursor.getString(4)),
                        createdAt = cursor.getLong(5),
                        updatedAt = cursor.getLong(6),
                        filePath = cursor.getString(7),
                    )
                )
            }
        }
        return items
    }

    fun deleteDiscussion(discussionId: String) {
        readableDatabase.rawQuery(
            "SELECT file_path FROM discussions WHERE discussion_id = ?",
            arrayOf(discussionId),
        ).use { cursor ->
            if (cursor.moveToFirst()) {
                val jsonFile = File(cursor.getString(0))
                val mdFile = File(jsonFile.parentFile, "${jsonFile.nameWithoutExtension}.md")
                runCatching { jsonFile.delete() }
                runCatching { mdFile.delete() }
            }
        }
        writableDatabase.delete("discussions", "discussion_id = ?", arrayOf(discussionId))
    }

    fun getAnalytics(userId: String): DiscussionAnalytics {
        val records = listDiscussions(userId)
        return computeAnalytics(
            records = records,
            storageDir = userDiscussionsDir(userId).absolutePath,
        )
    }

    private fun writeLocalFiles(record: DiscussionRecord): File {
        val dir = userDiscussionsDir(record.userId)
        val jsonFile = File(dir, "${record.discussionId}.json")
        val mdFile = File(dir, "${record.discussionId}.md")

        val jsonObj = JSONObject()
            .put("discussionId", record.discussionId)
            .put("userId", record.userId)
            .put("title", record.title)
            .put("category", record.category)
            .put("createdAt", record.createdAt)
            .put("updatedAt", record.updatedAt)
            .put("messages", JSONArray(encodeMessages(record.messages)))
        jsonFile.writeText(jsonObj.toString(2))

        val md = buildString {
            appendLine("# ${record.title}")
            appendLine()
            appendLine("- Category: `${record.category}`")
            appendLine("- User: `${record.userId}`")
            appendLine("- Updated: `${Instant.ofEpochSecond(record.updatedAt)}`")
            appendLine()
            for (msg in record.messages) {
                appendLine("### ${msg.role.uppercase()} (${msg.tsIso})")
                appendLine(msg.text)
                appendLine()
            }
        }
        mdFile.writeText(md)
        return jsonFile
    }

    private fun encodeMessages(messages: List<DiscussionMessage>): String {
        val arr = JSONArray()
        for (m in messages) {
            arr.put(
                JSONObject()
                    .put("role", m.role)
                    .put("text", m.text)
                    .put("ts", m.tsIso)
            )
        }
        return arr.toString()
    }

    private fun decodeMessages(raw: String): List<DiscussionMessage> {
        val arr = runCatching { JSONArray(raw) }.getOrNull() ?: return emptyList()
        return buildList {
            for (i in 0 until arr.length()) {
                val o = arr.optJSONObject(i) ?: continue
                add(
                    DiscussionMessage(
                        role = o.optString("role", "user"),
                        text = o.optString("text"),
                        tsIso = o.optString("ts"),
                    )
                )
            }
        }
    }

    companion object {
        val CATEGORIES = listOf(
            "CODING_MENTOR",
            "MEETING_INVITE",
            "INTERNSHIP_URGENT",
            "ACADEMIC",
            "GENERAL",
        )

        fun computeAnalytics(
            records: List<DiscussionRecord>,
            storageDir: String = "",
            today: LocalDate = LocalDate.now(ZoneOffset.UTC),
        ): DiscussionAnalytics {
            val byCat = CATEGORIES.associateWith { 0 }.toMutableMap()
            val last7 = linkedMapOf<String, Int>()
            for (offset in 6L downTo 0L) {
                last7[today.minusDays(offset).toString()] = 0
            }

            var totalMsgs = 0
            for (rec in records) {
                byCat[rec.category] = (byCat[rec.category] ?: 0) + 1
                totalMsgs += rec.messages.size
                val day = Instant.ofEpochSecond(rec.updatedAt).atOffset(ZoneOffset.UTC).toLocalDate().toString()
                if (day in last7) {
                    last7[day] = (last7[day] ?: 0) + 1
                }
            }
            return DiscussionAnalytics(
                totalDiscussions = records.size,
                totalMessages = totalMsgs,
                byCategory = byCat,
                last7Days = last7,
                storageDir = storageDir,
            )
        }
    }
}
