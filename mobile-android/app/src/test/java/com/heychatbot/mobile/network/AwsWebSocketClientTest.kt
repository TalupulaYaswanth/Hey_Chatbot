package com.heychatbot.mobile.network

import com.heychatbot.mobile.alarms.MeetingAlarmScheduler
import com.heychatbot.mobile.overlay.ScreenGrabAnalyzer
import com.heychatbot.mobile.security.AuthRepository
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
}
