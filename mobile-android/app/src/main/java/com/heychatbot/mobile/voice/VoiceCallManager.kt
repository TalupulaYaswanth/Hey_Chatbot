package com.heychatbot.mobile.voice

import android.content.Context
import android.content.Intent
import android.media.AudioAttributes
import android.media.AudioFormat
import android.media.AudioRecord
import android.media.MediaRecorder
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
import kotlin.math.sqrt

enum class VoiceTurnState {
    IDLE,
    KWS_STANDBY,
    SINGLE_TURN_ACTIVE,
    CONTINUOUS_CALL,
    RESPONDING,
}

/**
 * Google Assistant ("Hey Google -> Gemini") style Single-Turn Voice Engine:
 *
 * 1. KWS_STANDBY: Ephemeral local 16 kHz PCM ring-buffer Energy VAD gates microphone
 *    recognition so room discussions are discarded in volatile RAM (never recorded or sent 24/7).
 *    When speech energy crosses the noise floor, runs an offline-preferred KWS check for the wake phrase.
 * 2. SINGLE_TURN_ACTIVE: Opens strictly for one spoken command (Endpointer silence timeout),
 *    executes it cleanly, speaks the reply aloud (RESPONDING), and immediately returns to KWS_STANDBY.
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
    private var vadThread: Thread? = null
    private var singleTurnDeadlineMs: Long = 0L
    private var expectingFollowUpTurn: Boolean = false

    @Volatile
    var turnState: VoiceTurnState = VoiceTurnState.IDLE
        private set

    var isCallActive: Boolean = false
        private set
    var isWakeOnlyMode: Boolean = false
        private set
    var isContinuousCall: Boolean = false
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
                turnState = VoiceTurnState.RESPONDING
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
            if (!isCallActive) {
                turnState = VoiceTurnState.IDLE
                onStateChanged("Idle")
                return@post
            }
            when {
                isContinuousCall -> {
                    isWakeOnlyMode = false
                    turnState = VoiceTurnState.CONTINUOUS_CALL
                    beginListening()
                }
                expectingFollowUpTurn -> {
                    // Open exactly ONE 8.5s Single-Turn command window after speaking wake greeting
                    expectingFollowUpTurn = false
                    isWakeOnlyMode = false
                    singleTurnDeadlineMs = System.currentTimeMillis() + SINGLE_TURN_TIMEOUT_MS
                    turnState = VoiceTurnState.SINGLE_TURN_ACTIVE
                    beginListening()
                }
                else -> {
                    // Hey-Google behavior: single turn finished -> immediately close active gate back to KWS_STANDBY
                    isWakeOnlyMode = true
                    turnState = VoiceTurnState.KWS_STANDBY
                    beginVadStandbyOrKws()
                }
            }
        }
    }

    fun startCall(wakeOnly: Boolean = false) {
        if (!SpeechRecognizer.isRecognitionAvailable(context)) {
            onStateChanged("Speech recognition unavailable on this device")
            return
        }
        if (isCallActive && isWakeOnlyMode == wakeOnly && isContinuousCall == !wakeOnly) return
        stopVadMonitor()
        isWakeOnlyMode = wakeOnly
        isContinuousCall = !wakeOnly
        expectingFollowUpTurn = false
        isCallActive = true
        turnState = if (wakeOnly) VoiceTurnState.KWS_STANDBY else VoiceTurnState.CONTINUOUS_CALL
        if (wakeOnly) {
            beginVadStandbyOrKws()
        } else {
            beginListening()
        }
    }

    fun stopCall() {
        isCallActive = false
        isWakeOnlyMode = false
        isContinuousCall = false
        expectingFollowUpTurn = false
        isSpeaking = false
        turnState = VoiceTurnState.IDLE
        stopVadMonitor()
        mainHandler.removeCallbacksAndMessages(null)
        mainHandler.post {
            runCatching { recognizer?.stopListening() }
            runCatching { recognizer?.destroy() }
            recognizer = null
            runCatching { tts?.stop() }
            onStateChanged("Idle")
        }
    }

    fun speakReply(text: String, openSingleTurnAfterSpeak: Boolean = false) {
        val clean = text.trim()
        if (clean.isBlank()) {
            resumeAfterSpeak()
            return
        }
        expectingFollowUpTurn = openSingleTurnAfterSpeak && !isContinuousCall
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
            stopVadMonitor()
            runCatching { recognizer?.stopListening() }
            isSpeaking = true
            turnState = VoiceTurnState.RESPONDING
            onStateChanged("Speaking...")
            val id = UUID.randomUUID().toString()
            tts?.speak(clean.take(500), TextToSpeech.QUEUE_FLUSH, null, id)
        }
    }

    private fun stopVadMonitor() {
        vadThread?.interrupt()
        vadThread = null
    }

    /**
     * Stage 1 (KWS_STANDBY): Ephemeral 16 kHz PCM ring-buffer Energy VAD.
     * Ignores quiet room ambient audio (zero SpeechRecognizer chimes / zero cloud traffic)
     * and wakes Stage 2 KWS only when active voice RMS crosses noise floor.
     */
    private fun beginVadStandbyOrKws() {
        if (!isCallActive || !isWakeOnlyMode || isSpeaking) return
        stopVadMonitor()
        onStateChanged("KWS Standby (\"${wakePhraseProvider()}\")")

        val minBuf = AudioRecord.getMinBufferSize(
            16000,
            AudioFormat.CHANNEL_IN_MONO,
            AudioFormat.ENCODING_PCM_16BIT,
        )
        if (minBuf <= 0) {
            beginListening(preferOffline = true)
            return
        }

        vadThread = Thread {
            var recorder: AudioRecord? = null
            try {
                recorder = AudioRecord(
                    MediaRecorder.AudioSource.VOICE_RECOGNITION,
                    16000,
                    AudioFormat.CHANNEL_IN_MONO,
                    AudioFormat.ENCODING_PCM_16BIT,
                    (minBuf * 2).coerceAtLeast(3200),
                )
                if (recorder.state != AudioRecord.STATE_INITIALIZED) {
                    mainHandler.post { if (isCallActive && isWakeOnlyMode && !isSpeaking) beginListening(preferOffline = true) }
                    return@Thread
                }
                recorder.startRecording()
                val pcmFrame = ShortArray(1280) // 80 ms mono 16 kHz ephemeral frame
                // Short volatile ring buffer (~0.8s, overwritten in RAM only; zero persistence)
                val ringFrames = ArrayDeque<Double>(10)
                var speechHits = 0
                while (!Thread.currentThread().isInterrupted && isCallActive && isWakeOnlyMode && !isSpeaking) {
                    val read = recorder.read(pcmFrame, 0, pcmFrame.size)
                    if (read <= 0) {
                        Thread.sleep(60)
                        continue
                    }
                    var sumSq = 0.0
                    for (i in 0 until read) {
                        val s = pcmFrame[i].toDouble()
                        sumSq += s * s
                    }
                    val rms = sqrt(sumSq / read)
                    if (ringFrames.size >= 10) ringFrames.removeFirst()
                    ringFrames.addLast(rms)
                    if (rms > VAD_RMS_THRESHOLD) {
                        speechHits++
                        if (speechHits >= 2) {
                            break
                        }
                    } else {
                        speechHits = 0
                    }
                }
            } catch (_: SecurityException) {
                mainHandler.post {
                    isCallActive = false
                    turnState = VoiceTurnState.IDLE
                    onStateChanged("Microphone permission required")
                }
                return@Thread
            } catch (_: Throwable) {
                // Fall back smoothly to offline SpeechRecognizer wake check below
            } finally {
                runCatching { recorder?.stop() }
                runCatching { recorder?.release() }
            }
            if (isCallActive && isWakeOnlyMode && !isSpeaking && !Thread.currentThread().isInterrupted) {
                mainHandler.post {
                    if (isCallActive && isWakeOnlyMode && !isSpeaking) {
                        beginListening(preferOffline = true)
                    }
                }
            }
        }.apply {
            name = "HeyChatbot-VAD"
            isDaemon = true
            start()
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

    private fun beginListening(preferOffline: Boolean = false) {
        if (!isCallActive || isSpeaking) return
        if (turnState == VoiceTurnState.SINGLE_TURN_ACTIVE && System.currentTimeMillis() > singleTurnDeadlineMs) {
            isWakeOnlyMode = true
            turnState = VoiceTurnState.KWS_STANDBY
            beginVadStandbyOrKws()
            return
        }
        mainHandler.post {
            if (!isCallActive || isSpeaking) return@post
            runCatching {
                recognizer?.destroy()
                val sr = SpeechRecognizer.createSpeechRecognizer(context.applicationContext)
                sr.setRecognitionListener(object : RecognitionListener {
                    override fun onReadyForSpeech(params: Bundle?) =
                        onStateChanged(
                            when (turnState) {
                                VoiceTurnState.KWS_STANDBY -> "Checking wake..."
                                VoiceTurnState.SINGLE_TURN_ACTIVE -> "Listening (1 turn)..."
                                else -> "Listening..."
                            }
                        )

                    override fun onBeginningOfSpeech() =
                        onStateChanged(if (isWakeOnlyMode) "Hearing wake phrase..." else "Listening (speech)...")

                    override fun onRmsChanged(rmsdB: Float) = Unit
                    override fun onBufferReceived(buffer: ByteArray?) = Unit
                    override fun onEndOfSpeech() =
                        onStateChanged(if (isWakeOnlyMode) "KWS check..." else "Endpointer -> Processing...")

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
                            turnState = VoiceTurnState.IDLE
                            onStateChanged("Microphone permission required")
                            return
                        }
                        if (turnState == VoiceTurnState.SINGLE_TURN_ACTIVE) {
                            // Endpointer silence timeout -> return cleanly to KWS_STANDBY (no 24/7 loop)
                            isWakeOnlyMode = true
                            turnState = VoiceTurnState.KWS_STANDBY
                            beginVadStandbyOrKws()
                            return
                        }
                        if (isWakeOnlyMode) {
                            mainHandler.postDelayed({ beginVadStandbyOrKws() }, 300L)
                        } else {
                            mainHandler.postDelayed({ beginListening() }, 450L)
                        }
                    }

                    override fun onResults(results: Bundle?) {
                        val candidates = results?.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION).orEmpty()
                        val query = candidates.firstNotNullOfOrNull { parseSpokenWithWake(it) }
                        if (query.isNullOrBlank()) {
                            if (!isCallActive) return
                            if (turnState == VoiceTurnState.SINGLE_TURN_ACTIVE) {
                                // Empty single turn -> close gate immediately back to KWS_STANDBY
                                isWakeOnlyMode = true
                                turnState = VoiceTurnState.KWS_STANDBY
                                beginVadStandbyOrKws()
                            } else {
                                // Non-wake room discussion discarded silently in RAM -> return to VAD Standby
                                beginVadStandbyOrKws()
                            }
                            return
                        }
                        turnState = VoiceTurnState.RESPONDING
                        if (!isContinuousCall) {
                            // Single-turn assistant window closes back to KWS_STANDBY right after reply
                            isWakeOnlyMode = true
                        }
                        onStateChanged("Thinking...")
                        onSpokenQuery(query)
                    }
                })
                val intent = Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH).apply {
                    putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
                    putExtra(RecognizerIntent.EXTRA_PARTIAL_RESULTS, true)
                    putExtra(RecognizerIntent.EXTRA_MAX_RESULTS, 3)
                    putExtra(RecognizerIntent.EXTRA_SPEECH_INPUT_COMPLETE_SILENCE_LENGTH_MILLIS, 1100L)
                    putExtra(RecognizerIntent.EXTRA_SPEECH_INPUT_POSSIBLY_COMPLETE_SILENCE_LENGTH_MILLIS, 900L)
                    if (preferOffline || isWakeOnlyMode) {
                        putExtra(RecognizerIntent.EXTRA_PREFER_OFFLINE, true)
                    }
                }
                recognizer = sr
                sr.startListening(intent)
            }.onFailure {
                onStateChanged("Mic listen error")
                isCallActive = false
                turnState = VoiceTurnState.IDLE
            }
        }
    }

    fun destroy() {
        isCallActive = false
        isSpeaking = false
        turnState = VoiceTurnState.IDLE
        stopVadMonitor()
        mainHandler.removeCallbacksAndMessages(null)
        runCatching { recognizer?.destroy() }
        runCatching { tts?.stop(); tts?.shutdown() }
    }

    companion object {
        const val WAKE_ONLY_SIGNAL = "__WAKE_ONLY__"
        private const val SINGLE_TURN_TIMEOUT_MS = 8500L
        private const val VAD_RMS_THRESHOLD = 420.0
    }
}
