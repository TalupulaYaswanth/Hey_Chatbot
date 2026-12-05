package com.heychatbot.mobile.voice

import android.content.Context
import android.content.Intent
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
 * Hands-free voice call manager for "Call HeyChatbot" using Android's
 * built-in SpeechRecognizer and TextToSpeech.
 */
class VoiceCallManager(
    private val context: Context,
    private val onStateChanged: (String) -> Unit,
    private val onSpokenQuery: (String) -> Unit,
) {
    private val mainHandler = Handler(Looper.getMainLooper())
    private var recognizer: SpeechRecognizer? = null
    private var tts: TextToSpeech? = null
    private var ttsReady = false
    private var pendingSpeech: String? = null
    var isCallActive: Boolean = false
        private set

    init {
        tts = TextToSpeech(context.applicationContext) { status ->
            if (status == TextToSpeech.SUCCESS) {
                tts?.language = Locale.getDefault()
                ttsReady = true
                val queued = pendingSpeech
                pendingSpeech = null
                if (!queued.isNullOrBlank()) {
                    speakReply(queued)
                }
            }
        }
        tts?.setOnUtteranceProgressListener(object : UtteranceProgressListener() {
            override fun onStart(utteranceId: String?) = Unit
            override fun onError(utteranceId: String?) = resumeAfterSpeak()
            override fun onDone(utteranceId: String?) = resumeAfterSpeak()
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

    fun startCall() {
        if (!SpeechRecognizer.isRecognitionAvailable(context)) {
            onStateChanged("Speech recognition unavailable on this device")
            return
        }
        isCallActive = true
        beginListening()
    }

    fun stopCall() {
        isCallActive = false
        mainHandler.removeCallbacksAndMessages(null)
        mainHandler.post {
            runCatching { recognizer?.stopListening() }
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
            onStateChanged("Speaking...")
            val id = UUID.randomUUID().toString()
            tts?.speak(clean.take(500), TextToSpeech.QUEUE_FLUSH, null, id)
        }
    }

    private fun beginListening() {
        if (!isCallActive) return
        mainHandler.post {
            runCatching {
                recognizer?.destroy()
                val sr = SpeechRecognizer.createSpeechRecognizer(context.applicationContext)
                sr.setRecognitionListener(object : RecognitionListener {
                    override fun onReadyForSpeech(params: Bundle?) = onStateChanged("Listening...")
                    override fun onBeginningOfSpeech() = onStateChanged("Listening (speech)...")
                    override fun onRmsChanged(rmsdB: Float) = Unit
                    override fun onBufferReceived(buffer: ByteArray?) = Unit
                    override fun onEndOfSpeech() = onStateChanged("Processing voice...")
                    override fun onPartialResults(partialResults: Bundle?) = Unit
                    override fun onEvent(eventType: Int, params: Bundle?) = Unit

                    override fun onError(error: Int) {
                        if (!isCallActive) {
                            onStateChanged("Idle")
                            return
                        }
                        mainHandler.postDelayed({ beginListening() }, 500)
                    }

                    override fun onResults(results: Bundle?) {
                        val list = results?.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION)
                        val spoken = list?.firstOrNull()?.trim().orEmpty()
                        if (spoken.isBlank()) {
                            if (isCallActive) mainHandler.postDelayed({ beginListening() }, 350)
                            return
                        }
                        val stripped = spoken
                            .replace(Regex("(?i)^(?:hi|hello|hey)?[\\s,]*hey\\s+chat\\s*bot[,:\\s]*"), "")
                            .trim()
                        val query = if (stripped.isBlank()) "Hey Chatbot" else stripped
                        onStateChanged("Thinking...")
                        onSpokenQuery(query)
                    }
                })
                val intent = Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH).apply {
                    putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
                    putExtra(RecognizerIntent.EXTRA_PARTIAL_RESULTS, false)
                    putExtra(RecognizerIntent.EXTRA_MAX_RESULTS, 1)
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
        mainHandler.removeCallbacksAndMessages(null)
        runCatching { recognizer?.destroy() }
        runCatching { tts?.stop(); tts?.shutdown() }
    }
}
