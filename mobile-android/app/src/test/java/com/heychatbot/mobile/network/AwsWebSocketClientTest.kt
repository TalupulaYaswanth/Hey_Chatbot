package com.heychatbot.mobile.network

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class AwsWebSocketClientTest {

    @Test
    fun trustedUrlAllowlistBlocksPhishingAndRawIps() {
        assertTrue(AwsWebSocketClient.isTrustedMeetingOrMailUrl("https://meet.google.com/abc-defg-hij"))
        assertTrue(AwsWebSocketClient.isTrustedMeetingOrMailUrl("https://us02web.zoom.us/j/123456"))
        assertTrue(AwsWebSocketClient.isTrustedMeetingOrMailUrl("https://teams.microsoft.com/l/meetup-join/1"))
        assertTrue(AwsWebSocketClient.isTrustedMeetingOrMailUrl("https://mail.google.com/mail/u/0/#inbox"))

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
}
