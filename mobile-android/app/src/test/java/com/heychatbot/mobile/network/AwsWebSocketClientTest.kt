package com.heychatbot.mobile.network

import com.heychatbot.mobile.alarms.MeetingAlarmScheduler
import com.heychatbot.mobile.overlay.ScreenGrabAnalyzer
import com.heychatbot.mobile.security.AuthRepository
import com.heychatbot.mobile.storage.AppTriggersStore
import com.heychatbot.mobile.storage.DiscussionMessage
import com.heychatbot.mobile.storage.DiscussionRecord
import com.heychatbot.mobile.storage.DiscussionsStore
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class AwsWebSocketClientTest {

    @Test
    fun trustedUrlAllowlistBlocksPhishingAndRawIps() {
        assertTrue(AwsWebSocketClient.isTrustedMeetingOrMailUrl("https://meet.google.com/abc-defg-hij"))
        assertTrue(AwsWebSocketClient.isTrustedMeetingOrMailUrl("https://us02web.zoom.us/j/123456"))
        assertTrue(AwsWebSocketClient.isTrustedMeetingOrMailUrl("https://teams.microsoft.com/l/meetup-join/1"))
        assertTrue(AwsWebSocketClient.isTrustedMeetingOrMailUrl("https://mail.google.com/mail/u/0/#inbox"))
        assertTrue(AwsWebSocketClient.isTrustedMeetingOrMailUrl("https://codeforces.com/problemset"))

        assertFalse(AwsWebSocketClient.isTrustedMeetingOrMailUrl("https://evil.example.com/meet.google.com"))
        assertFalse(AwsWebSocketClient.isTrustedMeetingOrMailUrl("https://192.168.1.5/meet"))
        assertFalse(AwsWebSocketClient.isTrustedMeetingOrMailUrl("http://meet.google.com/abc-defg-hij"))
        assertFalse(AwsWebSocketClient.isTrustedMeetingOrMailUrl("https://user:pass@zoom.us/j/1"))
    }

    @Test
    fun signedBearerTokenHasTwoBase64UrlSegments() {
        val token = AwsWebSocketClient.createSignedBearerToken("test-signing-key", "pixel-test")
        val parts = token.split(".")
        assertEquals(2, parts.size)
        assertFalse(parts[0].contains("="))
        assertFalse(parts[1].contains("="))
    }

    @Test
    fun extractTrustedLinksFiltersOutPhishingUrls() {
        val modelText = """
            Join here: https://meet.google.com/xyz-abcd-efg
            Ignore suspicious link: https://evil-phish.example.com/login
            Practice: https://leetcode.com/problems/two-sum
        """.trimIndent()
        val links = ScreenGrabAnalyzer.extractTrustedLinks(modelText)
        assertEquals(
            listOf(
                "https://meet.google.com/xyz-abcd-efg",
                "https://leetcode.com/problems/two-sum",
            ),
            links,
        )
    }

    @Test
    fun computeTriggerEpochMillisSchedulesLeadTimeAndSkipsPastMeetings() {
        val now = 1_796_290_000_000L
        val futureStart = java.time.Instant.ofEpochMilli(now + 10 * 60_000L).toString()
        val trigger = MeetingAlarmScheduler.computeTriggerEpochMillis(futureStart, leadMinutes = 5, nowMillis = now)
        assertNotNull(trigger)
        assertEquals(now + 5 * 60_000L, trigger)

        val pastStart = java.time.Instant.ofEpochMilli(now - 60_000L).toString()
        assertNull(MeetingAlarmScheduler.computeTriggerEpochMillis(pastStart, leadMinutes = 1, nowMillis = now))
    }

    @Test
    fun pbkdf2PasswordHashingVerifiesCorrectAndRejectsWrongPassword() {
        val hash = AuthRepository.hashPassword("MySecretPass123")
        assertTrue(AuthRepository.verifyPassword("MySecretPass123", hash))
        assertFalse(AuthRepository.verifyPassword("WrongPassword", hash))
    }

    @Test
    fun discussionAnalyticsComputes7DayCountsAndCategories() {
        val today = java.time.LocalDate.of(2026, 12, 3)
        val tsToday = today.atStartOfDay().toEpochSecond(java.time.ZoneOffset.UTC) + 3600
        val records = listOf(
            DiscussionRecord(
                discussionId = "d1",
                userId = "u1",
                title = "Graphs",
                category = "CODING_MENTOR",
                messages = listOf(DiscussionMessage("user", "Hi", "2026-12-03T01:00:00Z")),
                createdAt = tsToday,
                updatedAt = tsToday,
                filePath = "/tmp/d1.json",
            ),
            DiscussionRecord(
                discussionId = "d2",
                userId = "u1",
                title = "Placement",
                category = "INTERNSHIP_URGENT",
                messages = listOf(
                    DiscussionMessage("user", "Prep", "2026-12-03T01:00:00Z"),
                    DiscussionMessage("assistant", "Ready", "2026-12-03T01:01:00Z"),
                ),
                createdAt = tsToday,
                updatedAt = tsToday,
                filePath = "/tmp/d2.json",
            ),
        )
        val analytics = DiscussionsStore.computeAnalytics(records, storageDir = "/tmp", today = today)
        assertEquals(2, analytics.totalDiscussions)
        assertEquals(3, analytics.totalMessages)
        assertEquals(1, analytics.byCategory["CODING_MENTOR"])
        assertEquals(1, analytics.byCategory["INTERNSHIP_URGENT"])
        assertEquals(2, analytics.last7Days["2026-12-03"])
    }

    @Test
    fun deriveHttpAndWsUrlsConvertCleanlyBetweenRenderSchemes() {
        assertEquals(
            "https://hey-chatbot-backend.onrender.com",
            AwsWebSocketClient.deriveHttpBaseUrl("wss://hey-chatbot-backend.onrender.com/ws"),
        )
        assertEquals(
            "wss://hey-chatbot-backend.onrender.com/ws",
            AwsWebSocketClient.deriveWsUrl("https://hey-chatbot-backend.onrender.com/"),
        )
    }

    @Test
    fun heyChatbotWakePhraseGetsImmediateGreetingLocally() {
        val resp = AwsWebSocketClient({}, {}, {}, {}).sendAiChat(
            backendHttpUrl = "https://hey-chatbot-backend.onrender.com",
            authToken = "hdr.sig",
            prompt = "Hey Chatbot",
        )
        assertTrue(resp.reply.contains("Hey Chatbot"))
        assertTrue(resp.actions.any { it.type == "save_discussion" })
    }

    @Test
    fun linkTriggerUrlAllowlistValidatesHttpsPublicHosts() {
        assertTrue(AppTriggersStore.isSafeHttpsTriggerUrl("https://meet.google.com/abc-defg-hij"))
        assertTrue(AppTriggersStore.isSafeHttpsTriggerUrl("https://zoom.us/j/123456"))
        assertFalse(AppTriggersStore.isSafeHttpsTriggerUrl("http://meet.google.com/abc-defg-hij"))
        assertFalse(AppTriggersStore.isSafeHttpsTriggerUrl("https://192.168.1.10/login"))
        assertFalse(AppTriggersStore.isSafeHttpsTriggerUrl("https://localhost/test"))
    }

    @Test
    fun offlineScreenGuideMessageInstructsUserToConnectNetwork() {
        assertTrue(ScreenGrabAnalyzer.OFFLINE_MESSAGE.contains("Connect your network", ignoreCase = true))
        assertTrue(ScreenGrabAnalyzer.OFFLINE_MESSAGE.contains("not able to tell", ignoreCase = true))
    }
}
