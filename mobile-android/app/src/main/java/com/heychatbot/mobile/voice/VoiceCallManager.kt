package com.heychatbot.mobile.voice

import android.content.Context
import android.content.Intent
import android.media.AudioAttributes
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.speech.RecognitionListener
import android.speech.RecognizerIntent
import android.speech.SpeechRecognizer
import android.speech.tts.TextToSpeech
import android.speech.tts.UtteranceProgressListener
import java.util.Locale
import java.util.UUID

/**
 * Hands-free wake & voice call manager for Hey Chatbot using Android's
 * built-in SpeechRecognizer and TextToSpeech. Supports custom wake phrases
 * and hands-free standby wake listening alongside full active voice calls.
 */
class VoiceCallManager(
    private val context: Context,
    private val onStateChanged: (String) -> Unit,
    private val onSpokenQuery: (String) -> Unit,
    private val wakePhraseProvider: () -> String = { "Hey Chatbot" },
) {
    private val mainHandler = Handler(Looper.getMainLooper())
    private var recognizer: SpeechRecognizer? = null
    private var tts: TextToSpeech? = null
    private var ttsReady = false
    private var pendingSpeech: String? = null
    private var isSpeaking = false
    var isCallActive: Boolean = false
        private set
    var isWakeOnlyMode: Boolean = false
        private set

    init {
        tts = TextToSpeech(context.applicationContext) { status ->
            if (status == TextToSpeech.SUCCESS) {
                tts?.language = Locale.getDefault()
                tts?.setAudioAttributes(
                    AudioAttributes.Builder()
                        .setUsage(AudioAttributes.USAGE_ASSISTANT)
                        .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH)
                        .build()
                )
                ttsReady = true
                val queued = pendingSpeech
                pendingSpeech = null
                if (!queued.isNullOrBlank()) {
                    speakReply(queued)
                }
            }
        }
        tts?.setOnUtteranceProgressListener(object : UtteranceProgressListener() {
            override fun onStart(utteranceId: String?) {
                isSpeaking = true
            }

            override fun onError(utteranceId: String?) {
                isSpeaking = false
                resumeAfterSpeak()
            }

            override fun onDone(utteranceId: String?) {
                isSpeaking = false
                resumeAfterSpeak()
            }
        })
    }

    private fun resumeAfterSpeak() {
        mainHandler.post {
            if (isCallActive) {
                beginListening()
            } else {
                onStateChanged("Idle")
            }
        }
    }

    fun startCall(wakeOnly: Boolean = false) {
        if (!SpeechRecognizer.isRecognitionAvailable(context)) {
            onStateChanged("Speech recognition unavailable on this device")
            return
        }
        if (isCallActive && isWakeOnlyMode == wakeOnly) return
        isWakeOnlyMode = wakeOnly
        isCallActive = true
        beginListening()
    }

    fun stopCall() {
        isCallActive = false
        isWakeOnlyMode = false
        isSpeaking = false
        mainHandler.removeCallbacksAndMessages(null)
        mainHandler.post {
            runCatching { recognizer?.stopListening() }
            runCatching { recognizer?.destroy() }
            recognizer = null
            runCatching { tts?.stop() }
            onStateChanged("Idle")
        }
    }

    fun speakReply(text: String) {
        val clean = text.trim()
        if (clean.isBlank()) {
            resumeAfterSpeak()
            return
        }
        if (!ttsReady) {
            pendingSpeech = clean
            if (isCallActive) {
                mainHandler.postDelayed({
                    if (!ttsReady && isCallActive) resumeAfterSpeak()
                }, 1200)
            }
            return
        }
        mainHandler.post {
            runCatching { recognizer?.stopListening() }
            isSpeaking = true
            onStateChanged("Speaking...")
            val id = UUID.randomUUID().toString()
            tts?.speak(clean.take(500), TextToSpeech.QUEUE_FLUSH, null, id)
        }
    }

    internal fun parseSpokenWithWake(spoken: String): String? {
        val custom = wakePhraseProvider().trim().ifBlank { "Hey Chatbot" }
        val normSpoken = spoken.lowercase().replace(Regex("[^a-z0-9\\s]"), " ").replace(Regex("\\s+"), " ").trim()
        if (normSpoken.isBlank()) return null

        val variants = buildList {
            val cleanCustom = custom.lowercase().replace(Regex("[^a-z0-9\\s]"), " ").replace(Regex("\\s+"), " ").trim()
            if (cleanCustom.isNotBlank()) {
                add(cleanCustom)
                val joinedCustom = cleanCustom.replace(" ", "")
                if (joinedCustom.length >= 4) add(joinedCustom)
            }
            add("hey chatbot")
            add("heychatbot")
            add("hey chat bot")
            add("a chatbot")
            add("hi chatbot")
            add("hello chatbot")
        }.distinct()

        for (phrase in variants) {
            val idx = normSpoken.indexOf(phrase)
            if (idx >= 0) {
                val trailing = normSpoken.substring(idx + phrase.length).trim()
                return if (trailing.isBlank()) WAKE_ONLY_SIGNAL else trailing
            }
        }
        return if (isWakeOnlyMode) null else spoken.trim()
    }

    private fun beginListening() {
        if (!isCallActive || isSpeaking) return
        mainHandler.post {
            if (!isCallActive || isSpeaking) return@post
            runCatching {
                recognizer?.destroy()
                val sr = SpeechRecognizer.createSpeechRecognizer(context.applicationContext)
                sr.setRecognitionListener(object : RecognitionListener {
                    override fun onReadyForSpeech(params: Bundle?) =
                        onStateChanged(if (isWakeOnlyMode) "Wake Ready (\"${wakePhraseProvider()}\")" else "Listening...")

                    override fun onBeginningOfSpeech() =
                        onStateChanged(if (isWakeOnlyMode) "Hearing voice..." else "Listening (speech)...")

                    override fun onRmsChanged(rmsdB: Float) = Unit
                    override fun onBufferReceived(buffer: ByteArray?) = Unit
                    override fun onEndOfSpeech() =
                        onStateChanged(if (isWakeOnlyMode) "Checking wake..." else "Processing voice...")

                    override fun onEvent(eventType: Int, params: Bundle?) = Unit

                    override fun onPartialResults(partialResults: Bundle?) {
                        if (!isWakeOnlyMode) return
                        val candidates = partialResults?.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION).orEmpty()
                        val matched = candidates.firstNotNullOfOrNull { parseSpokenWithWake(it) }
                        if (matched == WAKE_ONLY_SIGNAL) {
                            runCatching { sr.stopListening() }
                        }
                    }

                    override fun onError(error: Int) {
                        if (!isCallActive || isSpeaking) {
                            if (!isCallActive) onStateChanged("Idle")
                            return
                        }
                        if (error == SpeechRecognizer.ERROR_INSUFFICIENT_PERMISSIONS) {
                            isCallActive = false
                            onStateChanged("Microphone permission required")
                            return
                        }
                        val delayMs = if (isWakeOnlyMode) 750L else 450L
                        mainHandler.postDelayed({ beginListening() }, delayMs)
                    }

                    override fun onResults(results: Bundle?) {
                        val candidates = results?.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION).orEmpty()
                        val query = candidates.firstNotNullOfOrNull { parseSpokenWithWake(it) }
                        if (query.isNullOrBlank()) {
                            if (isCallActive) {
                                mainHandler.postDelayed({ beginListening() }, if (isWakeOnlyMode) 450L else 350L)
                            }
                            return
                        }
                        // Switch into active conversation mode once wake phrase is triggered
                        isWakeOnlyMode = false
                        onStateChanged("Thinking...")
                        onSpokenQuery(query)
                    }
                })
                val intent = Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH).apply {
                    putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
                    putExtra(RecognizerIntent.EXTRA_PARTIAL_RESULTS, true)
                    putExtra(RecognizerIntent.EXTRA_MAX_RESULTS, 3)
                }
                recognizer = sr
                sr.startListening(intent)
            }.onFailure {
                onStateChanged("Mic listen error")
                isCallActive = false
            }
        }
    }

    fun destroy() {
        isCallActive = false
        isSpeaking = false
        mainHandler.removeCallbacksAndMessages(null)
        runCatching { recognizer?.destroy() }
        runCatching { tts?.stop(); tts?.shutdown() }
    }

    companion object {
        const val WAKE_ONLY_SIGNAL = "__WAKE_ONLY__"
    }
}
