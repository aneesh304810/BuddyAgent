package app.buddy

import android.app.NotificationManager
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.hardware.Sensor
import android.hardware.SensorEvent
import android.hardware.SensorEventListener
import android.hardware.SensorManager
import android.media.AudioDeviceCallback
import android.media.AudioDeviceInfo
import android.media.AudioManager
import android.os.IBinder
import android.util.Log
import org.json.JSONArray
import org.json.JSONObject
import java.util.Locale

/**
 * Buddy on the phone. A foreground service, so it keeps listening and stays
 * connected with the screen off (Android shows a notification while it runs).
 * The phone is only ears and mouth: all thinking, memory and agents live on
 * your server.
 */
/** Earbuds and headphones: plugging one in can start Buddy. */
private val HEADSET_TYPES = setOf(
    AudioDeviceInfo.TYPE_BLUETOOTH_A2DP,
    AudioDeviceInfo.TYPE_BLUETOOTH_SCO,
    AudioDeviceInfo.TYPE_BLE_HEADSET,
    AudioDeviceInfo.TYPE_WIRED_HEADSET,
    AudioDeviceInfo.TYPE_WIRED_HEADPHONES,
    AudioDeviceInfo.TYPE_USB_HEADSET,
)

/** Malayalam nicknames you can call Buddy by, as speech recognition writes them in English letters. */
private const val NICKNAMES = "aliya|aliyaa|aliyo|aliya|alia|aliyane|machaa|macha|machane|machan|machambi"

/** "Hey Buddy, ...", "Buddy, ...", also as speech recognition often hears it ("hey body",
 *  "hey bud", "okay buddy"), after a filler word ("so hey buddy..."). */
private val WAKE_PHRASE = Regex(
    "^(?:(?:so|okay|ok|um|uh|and|well|yeah)[\\s,]+)?" +
        "(?:(?:hey|hi|hello|ok|okay|yo|eda|da)[\\s,]+(?:buddy|buddie|body|bodhi|birdie|bud|baddie|bro|brother|$NICKNAMES)" +
        "|buddy|buddie|bro|$NICKNAMES)" +
        "\\b[\\s,.!?]*(.*)$",
    RegexOption.IGNORE_CASE,
)

/** "..., buddy?" at the end: "can you hear me buddy". */
private val WAKE_AT_END = Regex("^(.+?)[\\s,]+(?:hey\\s+)?(?:buddy|buddie|bro|$NICKNAMES)[.!?]*$", RegexOption.IGNORE_CASE)

/** The same in Malayalam script, as the recogniser writes it in Malayalam mode: ബഡി, ബ്രോ, അളിയാ, മച്ചാ.
 *  (No \b here: Java's word boundaries don't understand Malayalam letters.) */
private const val ML_NAMES = "ബഡി|ബഡ്ഡി|ബ്രോ|അളിയാ|അളിയ|അളിയോ|അളിയനേ|മച്ചാ|മച്ചാനെ|മച്ചാനേ|മച്ചമ്പി"
private val WAKE_ML = Regex("^(?:(?:ഹേയ്|ഹായ്|എടാ|ഡാ)[\\s,]*)?(?:$ML_NAMES)[\\s,.!?]*(.*)$")
private val WAKE_ML_AT_END = Regex("^(.+?)[\\s,]+(?:$ML_NAMES)[\\s.!?]*$")

/** "Are you listening?", "you there?", "can you hear me?": a check-in, like calling its name. */
private val CHECK_IN = Regex(
    "^(?:(?:hey\\s+)?(?:buddy|bro|$NICKNAMES|$ML_NAMES)[\\s,]+)?(?:are you (?:listening|there|awake)(?: to me)?|you there|" +
        "can you hear me|are you with me|കേൾക്കുന്നുണ്ടോ|കേക്കുന്നുണ്ടോ|അവിടെ ഉണ്ടോ|ഉണ്ടോ അവിടെ|" +
        "kelkkunnundo|kekkunnundo|avide undo)(?:[\\s,]+(?:buddy|bro|$NICKNAMES|$ML_NAMES))?[\\s?.!]*$",
    RegexOption.IGNORE_CASE,
)

/** "Listen to me", "listen up", "Buddy listen": getting Buddy's attention, not a question yet. */
private val LISTEN_ME = Regex(
    "^(?:(?:hey\\s+)?(?:buddy|bro|$NICKNAMES)[\\s,]+)?listen(?: to me| up| here| buddy| bro)?" +
        "(?:[\\s,]+(?:buddy|bro|$NICKNAMES))?[\\s.!?]*$",
    RegexOption.IGNORE_CASE,
)

class BuddyService : Service() {

    companion object {
        const val ACTION_START = "app.buddy.START"
        const val ACTION_STOP = "app.buddy.STOP"
        const val ACTION_TOGGLE = "app.buddy.TOGGLE"
        const val ACTION_APPROVE = "app.buddy.APPROVE"
        const val ACTION_DECLINE = "app.buddy.DECLINE"
        private const val TAG = "BuddyService"

        /** The running service, for the screen's buttons. Null when Buddy is stopped. */
        var instance: BuddyService? = null
            private set

        fun start(context: Context) {
            context.startForegroundService(
                Intent(context, BuddyService::class.java).setAction(ACTION_START)
            )
        }
    }

    private lateinit var prefs: BuddyPrefs
    @Volatile private var screenOff = false
    @Volatile private var whisperOnServer = false
    @Volatile private var liveOn = false      // the server hears Talk turns as they're spoken (live hearing)
    @Volatile private var liveEndMs = 3200L   // and the phone ends a turn itself only after this much silence
    private var switchedOnClose = false  // Listen-in because the phone was closed: Talk again when opened

    /** Screen off (phone closed or locked) or on: Automatic speech switches ears. */
    private val screenWatch = object : android.content.BroadcastReceiver() {
        override fun onReceive(context: Context, intent: Intent) {
            screenOff = intent.action == Intent.ACTION_SCREEN_OFF
            if (phoneClosed(screenOff || folded)) return
            if (prefs.speechEngine == "auto" && whisperOnServer && (phoneEars.active || serverEars.active)) {
                startListening(activeMode)  // stops the current ears and starts the right ones
            }
        }
    }

    /** Phone closed (folded, or the screen off) with a headset on: Listen-in; opened again: back to Talk.
     *  True if it switched. */
    private fun phoneClosed(closed: Boolean): Boolean {
        if (prefs.closedListenIn && headsetConnected()) {
            if (closed && ears.active && activeMode == Mode.TALK) {
                switchedOnClose = true
                startListening(Mode.LISTEN_IN)
                return true
            }
            if (!closed && switchedOnClose && ears.active && activeMode == Mode.LISTEN_IN) {
                switchedOnClose = false
                startListening(Mode.TALK)
                return true
            }
        }
        if (!closed) switchedOnClose = false
        return false
    }

    // The Fold's hinge: folding it shut counts as closing the phone, even when the cover screen stays on.
    @Volatile private var folded = false
    private val hingeTimer = android.os.Handler(android.os.Looper.getMainLooper())
    private val hinge = object : SensorEventListener {
        override fun onSensorChanged(event: SensorEvent) {
            val angle = event.values[0]
            val nowFolded = when {
                angle < 25f -> true
                angle > 120f -> false
                else -> return  // half open: leave things as they are
            }
            hingeTimer.removeCallbacksAndMessages(null)
            if (nowFolded == folded) return
            hingeTimer.postDelayed({  // 1.5 s, so passing through an angle doesn't count
                folded = nowFolded
                phoneClosed(folded || screenOff)
            }, 1_500)
        }

        override fun onAccuracyChanged(sensor: Sensor?, accuracy: Int) {}
    }

    /** Does the server have Whisper? Asked on every connect. */
    private fun checkWhisper(link: ServerLink) {
        Thread {
            whisperOnServer = runCatching {
                okhttp3.OkHttpClient().newCall(okhttp3.Request.Builder().url(link.baseUrl + "/health").build())
                    .execute().use { JSONObject(it.body?.string() ?: "{}").optBoolean("whisper") }
            }.getOrDefault(false)
        }.start()
    }

    private lateinit var phoneEars: Ears
    private lateinit var serverEars: ServerEars

    /** The ears in use: whichever is listening, else the one chosen in Settings. */
    private val ears: Hearing
        get() = when {
            serverEars.active -> serverEars
            phoneEars.active -> phoneEars
            prefs.speechEngine == "server" -> serverEars
            // Live hearing: your words go to the server as you say them, so it answers sooner and isn't
            // thrown by a pause. First choice for Talk whenever the server offers it.
            prefs.speechEngine == "auto" && liveOn && activeMode == Mode.TALK -> serverEars
            // Automatic: Whisper on your server for continuous listening (Talk hands-free, Listen-in,
            // or the phone closed). The phone's recognizer hears one phrase per session, so it restarts
            // every few seconds and beeps each time; it's kept for single tap-to-talk questions.
            // Groq (the server's fast recognition for Talk) is at its free limit: the phone's own
            // recognizer (Samsung's or Google's) for Talk until it resets, not the slow server model.
            prefs.speechEngine == "auto" && activeMode == Mode.TALK && !screenOff &&
                android.os.SystemClock.elapsedRealtime() < phoneUntil -> phoneEars
            // Best quality for little or no cost: Whisper (Groq's free tier, then this server) when the phone's
            // recognizer would do worse: you speak another language than English (now, or in the last few days),
            // or it recently misheard a name. Quick English questions stay on the phone: instant, and no quota.
            prefs.speechEngine == "auto" && whisperOnServer && activeMode == Mode.TALK && needsWhisper() -> serverEars
            prefs.speechEngine == "auto" && whisperOnServer &&
                (screenOff || activeMode == Mode.LISTEN_IN || prefs.handsFree) -> serverEars
            else -> phoneEars
        }
    private lateinit var mouth: Mouth
    private lateinit var calls: CallWatcher
    private lateinit var button: EarbudButton
    private var client: BuddyClient? = null
    private var foreground = false

    private var activeMode = Mode.TALK // the mode the microphone was started in
    private var replyOpen = false      // Buddy's current reply is still arriving
    private var muted = false          // after an interrupt, drop the rest of the old reply
    private var resumeAfterCall: Mode? = null

    override fun onBind(intent: Intent?): IBinder? = null

    private var diagMonitor: DiagMonitor? = null

    override fun onCreate() {
        super.onCreate()
        instance = this
        prefs = BuddyPrefs(this)
        Diag.enabled = { BuddyPrefs(this).diagnostics }
        Diag.event("background", if (prefs.serviceAlive) "service_restarted" else "service_started")
        prefs.serviceAlive = true
        diagMonitor = DiagMonitor(this) { message -> client?.send(message) ?: false }.also { it.start() }
        registerReceiver(screenWatch, android.content.IntentFilter().apply {
            addAction(Intent.ACTION_SCREEN_OFF)
            addAction(Intent.ACTION_SCREEN_ON)
        })
        getSystemService(SensorManager::class.java)?.let { sensors ->
            sensors.getDefaultSensor(Sensor.TYPE_HINGE_ANGLE)?.let { sensors.registerListener(hinge, it, SensorManager.SENSOR_DELAY_NORMAL) }
        }
        Notes.createChannels(this)
        val onActive = { on: Boolean ->
            BuddyState.update { it.copy(listening = on) }
            refreshNotification()
            BuddyTile.update(this)
        }
        val onProblem = { problem: String -> BuddyState.add(Line(problem, Speaker.ERROR)) }
        if (prefs.beepMuted) {  // the app stopped while the listening beep was muted: give sound back
            val audio = getSystemService(AudioManager::class.java)
            for (stream in intArrayOf(AudioManager.STREAM_MUSIC, AudioManager.STREAM_SYSTEM)) {
                runCatching { audio.adjustStreamVolume(stream, AudioManager.ADJUST_UNMUTE, 0) }
            }
            prefs.beepMuted = false
        }
        phoneEars = Ears(this, onHeard = ::heard, onActive = onActive, onProblem = onProblem,
            speaking = { this::mouth.isInitialized && mouth.speaking },
            paused = { this::mouth.isInitialized && mouth.speaking && !headsetConnected() },
            onEnd = { voiceSent(server = false) })
        serverEars = ServerEars(
            earbudMic = { earbudMicOn },
            send = { message -> client?.send(message) ?: false },
            onHeard = ::heard, onActive = onActive, onProblem = onProblem,
            // On the loudspeaker Buddy would hear itself; with earbuds that's no problem.
            paused = { mouth.speaking && activeMode == Mode.TALK && !headsetConnected() },
            endSilenceMs = { BuddyPrefs(this).endSilenceMs },  // the full pause: fewer cut-off sentences
            noiseSuppress = { BuddyPrefs(this).noiseSuppress },
            vadFactory = { SileroVad(this) },
            onSent = { voiceSent(server = true) },
            live = { liveOn && activeMode == Mode.TALK },
            liveEndMs = { liveEndMs },
        )
        mouth = Mouth(this, onMissingVoice = { name ->
            BuddyState.add(Line("To hear me in $name, add its voice: phone Settings → Text-to-speech → " +
                "Google → Install voice data → $name.", Speaker.ERROR))
        }) { on ->
            if (on) {
                phoneEars.releaseMute()  // before the first word plays
                if (!headsetConnected()) phoneEars.hold()  // on the loudspeaker it would hear itself
            } else {
                speechEndedAt = android.os.SystemClock.elapsedRealtime()
                if (pendingMode != null) main.postDelayed({ applyPendingMode() }, 400)
            }
            BuddyState.update { it.copy(speaking = on) }
            // Buddy's voice plays through the speech engine, which Android counts as another
            // app: claim the earbud button back after every reply.
            if (!on) {
                claimEarbud()
                // Just answered something asked with "Hey Buddy": a follow-up needs no wake phrase.
                if (answeringRoom) openConversation()
            }
        }
        calls = CallWatcher(this, ::callChanged)
        button = EarbudButton(this) { toggle() }
        calls.start()
        // Reports the earbuds already connected straight away, then every change.
        getSystemService(AudioManager::class.java).registerAudioDeviceCallback(headsets, main)
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (!foreground && !goForeground()) return START_NOT_STICKY
        when (intent?.action) {
            ACTION_STOP -> {
                shutDown()
                return START_NOT_STICKY
            }
            ACTION_TOGGLE -> toggle()
            ACTION_APPROVE -> answerApproval(true)
            ACTION_DECLINE -> answerApproval(false)
        }
        connect()
        button.claim()
        // Not sticky: Android can't restart a microphone service from the background.
        return START_NOT_STICKY
    }

    fun voices(): List<VoiceChoice> = if (::mouth.isInitialized) mouth.voices() else emptyList()

    fun useVoice(name: String) {
        if (::mouth.isInitialized) main.post { mouth.useVoice(name, "Hey, it's Buddy. How do I sound?") }
    }

    /** The natural voice (Buddy's phone-call voice) on or off, with a line to hear it. */
    fun useNaturalVoice(on: Boolean) {
        if (::mouth.isInitialized) main.post {
            mouth.useNatural(on, if (on) "Hey, it's Buddy. This is my natural voice." else null)
        }
    }

    /** Make Buddy the app that receives the earbud's play/pause tap. */
    fun claimEarbud() {
        if (::button.isInitialized) main.post { button.claim() }
    }

    override fun onDestroy() {
        Diag.event("background", "service_stopped")
        diagMonitor?.stop()
        prefs.serviceAlive = false
        runCatching { unregisterReceiver(screenWatch) }
        phoneEars.destroy()
        serverEars.destroy()
        watchdog.removeCallbacksAndMessages(null)
        tone?.release()
        getSystemService(SensorManager::class.java)?.unregisterListener(hinge)
        hingeTimer.removeCallbacksAndMessages(null)
        mouth.shutdown()
        calls.stop()
        getSystemService(AudioManager::class.java).unregisterAudioDeviceCallback(headsets)
        stopListenMic()
        button.release()
        calendarTimer.removeCallbacksAndMessages(null)
        useEarbudMic(false)
        client?.close()
        client = null
        instance = null
        BuddyState.update { it.copy(running = false, online = false, listening = false, speaking = false) }
        super.onDestroy()
    }

    // --- connection ------------------------------------------------------

    private fun connect() {
        if (client != null) return
        val link = prefs.link ?: run {
            BuddyState.update { it.copy(connection = "not set up") }
            return
        }
        client = BuddyClient(link, ::onServer) { status ->
            BuddyState.update {
                it.copy(
                    online = status == BuddyClient.Status.ONLINE,
                    connection = when (status) {
                        BuddyClient.Status.CONNECTING -> "connecting…"
                        BuddyClient.Status.ONLINE -> "online"
                        BuddyClient.Status.OFFLINE -> "offline — retrying"
                        BuddyClient.Status.BAD_TOKEN -> "wrong token — check the server link"
                    },
                )
            }
            refreshNotification()
            if (status == BuddyClient.Status.ONLINE || status == BuddyClient.Status.OFFLINE) {
                diagMonitor?.connection(status == BuddyClient.Status.ONLINE)
            }
            if (status == BuddyClient.Status.ONLINE) {
                checkWhisper(link)
                liveHello()  // a new connection: ask again whether live hearing can be used
                PhoneBridge.flush()  // notifications that arrived while offline
                syncCalendar()
                LocationShare.maybeSend(this, force = true)
            }
        }.also { it.connect() }
        scheduleCalendarSync()
    }

    /** For the phone bridge: send without telling the user if offline. */
    fun sendQuietly(message: JSONObject): Boolean = client?.send(message) ?: false

    /** Settings → voice speed: hear the new speed straight away. */
    fun previewVoice() {
        mouth.stop()
        mouth.speak("This is how fast I'll talk.")
    }

    /** Read a message aloud (a lesson, a long alert), a sentence at a time; tap again to stop. */
    fun readAloud(text: String) {
        if (!::mouth.isInitialized) return
        if (mouth.speaking) {
            mouth.stop()
            return
        }
        text.replace("**", "").replace(Regex("""https://\S+"""), "")
            .split(Regex("""(?<=[.!?])\s+|\n+"""))
            .map { it.trim().trimStart('-', '•', ' ') }
            .filter { it.isNotBlank() }
            .forEach { mouth.speak(it) }
    }

    /** Thumbs on something Buddy said on its own (null clears): Buddy learns which kinds of message matter. */
    fun rateNudge(id: String, rating: Int?) {
        val message = JSONObject().put("type", "rate_nudge").put("id", id)
            .put("up", if (rating == null) JSONObject.NULL else rating > 0)
        if (sendQuietly(message)) BuddyState.ratedNudge(id, rating)
        else BuddyState.add(Line("Not connected, so the rating wasn't saved.", Speaker.ERROR))
    }

    /** Thumbs on a reply (null clears): shown per model and purpose in Insights. */
    fun rate(turn: String, rating: Int?) {
        val message = JSONObject().put("type", "rate").put("turn", turn)
            .put("up", if (rating == null) JSONObject.NULL else rating > 0)
        if (sendQuietly(message)) BuddyState.rated(turn, rating)
        else BuddyState.add(Line("Not connected, so the rating wasn't saved.", Speaker.ERROR))
    }

    private val calendarTimer = android.os.Handler(android.os.Looper.getMainLooper())
    private val main = android.os.Handler(android.os.Looper.getMainLooper())

    private fun scheduleCalendarSync() {
        calendarTimer.removeCallbacksAndMessages(null)
        calendarTimer.postDelayed({
            syncCalendar()
            scheduleCalendarSync()
        }, 30 * 60 * 1000L)
    }

    /** Send this phone's next week of calendar events, if the user turned it on. */
    fun syncCalendar() {
        if (!prefs.shareCalendar) return
        Thread {
            val message = runCatching { PhoneBridge.calendar(this) }.getOrNull() ?: return@Thread
            PhoneBridge.send(message)
        }.start()
    }

    /** After the server link changes. */
    fun reconnect() {
        client?.close()
        client = null
        connect()
    }

    private fun send(message: JSONObject): Boolean {
        val sent = client?.send(message) ?: false
        if (!sent) BuddyState.add(Line("Not connected to your server yet.", Speaker.ERROR))
        return sent
    }

    // --- "heard you": a tick and a buzz the moment your words leave, a live status, timings ---
    private class VoiceTrace(val sentAt: Long, val waitMs: Long, val server: Boolean) {
        var heardAt = 0L
        var sttMs = -1L
        var engine = if (server) "server" else "phone"
        var thinkingAt = 0L
    }
    private var voiceTrace: VoiceTrace? = null
    private val missWatch = android.os.Handler(android.os.Looper.getMainLooper())
    private val vibrator by lazy {
        runCatching { getSystemService(android.os.VibratorManager::class.java)?.defaultVibrator }.getOrNull()
    }

    private fun heardCue() {
        phoneEars.releaseMute()
        runCatching { tone?.startTone(android.media.ToneGenerator.TONE_PROP_BEEP, 40) }
        runCatching { vibrator?.vibrate(android.os.VibrationEffect.createPredefined(android.os.VibrationEffect.EFFECT_TICK)) }
    }

    private fun missCue() {
        phoneEars.releaseMute()
        runCatching { tone?.startTone(android.media.ToneGenerator.TONE_PROP_NACK, 160) }
        runCatching { vibrator?.vibrate(android.os.VibrationEffect.createWaveform(longArrayOf(0, 40, 90, 40), -1)) }
    }

    /** Your words just left for the server (or the phone's recognizer heard you stop). Talk mode only:
     *  in Listen-in, room talk would tick all day. */
    private fun voiceSent(server: Boolean) {
        if (activeMode != Mode.TALK || !ears.active) return
        heardCue()
        val now = android.os.SystemClock.elapsedRealtime()
        voiceTrace = VoiceTrace(now, if (server) prefs.endSilenceMs else 0L, server)
        BuddyState.status(if (server) "Heard you · turning it into text…" else "Heard you…")
        missWatch.removeCallbacksAndMessages(null)
        missWatch.postDelayed({
            val t = voiceTrace ?: return@postDelayed
            if (t.heardAt != 0L) return@postDelayed
            if (!t.server) { voiceTrace = null; return@postDelayed }  // phone recognizer: often just a cough
            missCue()
            BuddyState.status("Didn't reach Buddy: check the connection")
            mouth.speak("I didn't catch that. Can you say it again?", quiet = true)
            sendTiming(t, "timeout")
            voiceTrace = null
        }, if (server) 8_000L else 6_000L)
    }

    /** The server's text for a clip arrived (or the phone recognizer's): note when, then route it. */
    /** Automatic: is the phone's recognizer likely to get this wrong? */
    private fun needsWhisper(): Boolean {
        if (System.currentTimeMillis() < prefs.whisperUntil) return true
        val lang = prefs.talkLanguage.lowercase()
        return lang.isNotBlank() && lang.removePrefix("auto:").split(",").any { it.isNotBlank() && !it.trim().startsWith("en") }
    }

    private fun preferWhisper(days: Int) {
        val until = System.currentTimeMillis() + days * 24L * 3600 * 1000
        if (until > prefs.whisperUntil) prefs.whisperUntil = until
    }

    /** Tell the server how Talk mode will be spoken to, so it can say whether live hearing can be used
     *  (in Talk), or that it isn't needed (Listen-in: other people's speech never goes there). */
    private fun liveHello() {
        if (activeMode == Mode.TALK) {
            client?.send(JSONObject().put("type", "live").put("op", "hello")
                .put("lang", prefs.talkLanguage.ifEmpty { Locale.getDefault().toLanguageTag() }))
        } else {
            liveOn = false
            client?.send(JSONObject().put("type", "live").put("op", "bye"))
        }
    }

    /** The server says live hearing is on or off. Turned on while the phone's own recognizer is listening in
     *  Talk: change over to it now. */
    private fun liveState(event: ServerEvent.LiveState) {
        val turnedOn = event.on && !liveOn
        liveOn = event.on
        liveEndMs = event.endMs.coerceIn(1_000L, 10_000L)
        if (turnedOn && prefs.speechEngine == "auto" && activeMode == Mode.TALK && phoneEars.active) {
            startListening(Mode.TALK)
        }
    }

    private fun voiceHeard(event: ServerEvent.Heard) {
        missWatch.removeCallbacksAndMessages(null)
        serverEars.turnOver(event.id)  // a live turn: the server has called it finished
        if (event.engine == "live" && voiceTrace == null && event.text.isNotBlank()) {
            // Live hearing ended the turn before the phone did: the tick and the timings start here.
            heardCue()
            voiceTrace = VoiceTrace(android.os.SystemClock.elapsedRealtime(), maxOf(0L, event.waitMs), server = true)
        }
        if (event.lang.isNotBlank() && !event.lang.lowercase().startsWith("en")) preferWhisper(3)  // Malayalam & co.
        val t = voiceTrace
        if (t != null && t.heardAt == 0L) {
            t.heardAt = android.os.SystemClock.elapsedRealtime()
            t.sttMs = event.sttMs
            if (event.engine.isNotBlank()) t.engine = event.engine
        }
        if (event.text.isBlank()) {
            if (activeMode == Mode.TALK && event.missed.isNotBlank()) {
                missCue()
                BuddyState.status(when (event.missed) {
                    "not_you" -> "That didn't sound like you (voice match), so I left it"
                    "unclear" -> "Too unclear to be sure: say it again?"
                    else -> "Didn't catch any words: say it again?"
                })
                if (t != null) sendTiming(t, event.missed)
                voiceTrace = null
            }
            return
        }
        serverEars.heard(event.text, event.lang)
    }

    private fun sendTiming(t: VoiceTrace, missed: String = "") {
        val now = android.os.SystemClock.elapsedRealtime()
        val json = JSONObject().put("type", "voice_timing").put("engine", t.engine).put("wait_ms", t.waitMs)
            .put("missed", missed)
        if (t.server && t.heardAt > 0 && t.sttMs >= 0) {
            json.put("stt_ms", t.sttMs).put("network_ms", maxOf(0L, t.heardAt - t.sentAt - t.sttMs))
        }
        if (missed.isEmpty()) {
            val heardAt = if (t.heardAt > 0) t.heardAt else t.sentAt
            val thinkingAt = if (t.thinkingAt > 0) t.thinkingAt else heardAt
            json.put("to_thinking_ms", thinkingAt - heardAt).put("first_word_ms", now - thinkingAt)
                .put("total_ms", t.waitMs + (now - t.sentAt))
        }
        client?.send(json)
    }

    // --- "got it": a soft tone when the question arrives, and no silent waits ---------------
    private val tone by lazy { runCatching { android.media.ToneGenerator(AudioManager.STREAM_MUSIC, 35) }.getOrNull() }
    private val watchdog = android.os.Handler(android.os.Looper.getMainLooper())

    private fun thinking(on: Boolean) {
        watchdog.removeCallbacksAndMessages(null)
        BuddyState.update { it.copy(thinking = on) }
        if (!on) return
        voiceTrace?.let { if (it.thinkingAt == 0L) it.thinkingAt = android.os.SystemClock.elapsedRealtime() }
        BuddyState.status("Got it · thinking…")
        phoneEars.releaseMute()
        tone?.startTone(android.media.ToneGenerator.TONE_PROP_ACK, 120)
        watchdog.postDelayed({ mouth.speak("Still working on it.", quiet = true) }, 20_000)
        watchdog.postDelayed({
            BuddyState.update { it.copy(thinking = false) }
            mouth.speak("Sorry, I lost that one. Can you ask again?")
        }, 75_000)
    }

    private fun onServer(event: ServerEvent) {
        if (event !is ServerEvent.Thinking && event !is ServerEvent.Heard && BuddyState.ui.value.thinking) {
            thinking(false)  // the answer (or an error, or a question) has started
        }
        when (event) {
            is ServerEvent.Say -> if (!muted) {
                voiceTrace?.let { sendTiming(it); voiceTrace = null }  // Buddy's first word: the timing is complete
                if (event.filler) {
                    BuddyState.status(event.text)
                } else {
                    BuddyState.buddySentence(event.display ?: event.text, newReply = !replyOpen)
                    replyOpen = true
                }
                mouth.speak(event.text)
            }
            is ServerEvent.Cards -> BuddyState.attachCards(event.json)
            is ServerEvent.Words -> Vocabulary.words = event.words
            is ServerEvent.Done -> {
                replyOpen = false
                BuddyState.replyDone(event.turn, event.how)
                if (pendingMode != null && !mouth.speaking) main.postDelayed({ applyPendingMode() }, 400)
            }
            ServerEvent.Thinking -> thinking(true)
            is ServerEvent.Heard -> voiceHeard(event)
            is ServerEvent.LiveState -> liveState(event)
            is ServerEvent.LivePartial -> if (activeMode == Mode.TALK && event.text.isNotBlank()) {
                BuddyState.status(event.text + "…")  // your words as they're heard
            }
            is ServerEvent.SpeechLimit -> speechLimit(event.seconds)
            is ServerEvent.SpeechHint -> preferWhisper(event.days)
            ServerEvent.Waiting -> BuddyState.status("Go on…")
            is ServerEvent.DiagPong -> diagMonitor?.pong(event.t)
            ServerEvent.DiagOff -> Diag.serverOff = true
            is ServerEvent.VoiceStatus -> BuddyState.update {
                it.copy(voiceInstalled = event.installed, voiceEnrolled = event.enrolled, voiceOn = event.on,
                        voiceSentences = event.sentences, voiceConsentVersion = event.consentVersion,
                        voicePolicyUrl = event.policyUrl)
            }
            is ServerEvent.VoiceEnrolled -> {
                BuddyState.update { it.copy(enrollStep = -1, enrollResult = event.text) }
                resumeAfterEnrol?.let { startListening(it) }
                resumeAfterEnrol = null
            }
            is ServerEvent.SwitchMode -> {
                // After Buddy has finished saying it (Talk would otherwise hear its own reply).
                pendingMode = if (event.mode == "listen") Mode.LISTEN_IN else Mode.TALK
                if (!mouth.speaking && !replyOpen) applyPendingMode()
            }
            is ServerEvent.CalendarAdd -> {
                val error = PhoneBridge.addEvent(this, event.title, event.startMs, event.endMs, event.notes)
                PhoneBridge.send(JSONObject().put("type", "calendar_result").put("id", event.id).put("ok", error == null)
                    .apply { if (error != null) put("error", error) })
                if (error == null) syncCalendar()  // the server sees the new event straight away
            }
            is ServerEvent.Reply -> {
                val error = ReplyStore.send(this, event.app, event.chat, event.text)
                PhoneBridge.send(JSONObject().put("type", "reply_result").put("id", event.id).put("ok", error == null)
                    .apply { if (error != null) put("error", error) })
            }
            is ServerEvent.Form -> if (!FormHelper.request(event.action, event.id, event.fills?.let { JSONArray(it) })) {
                PhoneBridge.send(JSONObject().put("type", if (event.action == "fill") "form_result" else "form_screen")
                    .put("id", event.id).put("error", "helper_off"))
            }
            is ServerEvent.OpenLinks -> when {
                event.compare.isEmpty() -> Links.open(this, event.links)
                // "Compare Uber and Lyft": read both apps' prices (needs the reader on and the phone unlocked).
                RideReader.compare(event.links, event.compare) -> Unit
                else -> {
                    PhoneBridge.send(JSONObject().put("type", "ride_screen").put("compare", event.compare)
                        .put("error", "reader_off").put("last", true))
                    Links.open(this, event.links)
                }
            }
            is ServerEvent.Approval -> {
                BuddyState.update { it.copy(approval = event.question) }
                Notes.approval(this, event.question)
            }
            is ServerEvent.Nudge -> {
                BuddyState.add(Line(event.display ?: event.text, Speaker.NUDGE, event.jobId, opensInsights = event.kind == "health",
                    kind = event.kind, cards = event.cards, nudgeId = event.id, category = event.category))
                val link = if (event.kind == "email") firstLink(event.cards) else null  // the urgent email, in Gmail
                // How loud (learned from your thumbs): alert pops up and is spoken, notify is a silent
                // notification, quiet stays in the chat.
                if (event.kind != "ride" && event.level != "quiet")  // Uber / Lyft show their own
                    Notes.nudge(this, event.text, event.jobId, link, "Open in Gmail", quiet = event.level == "notify")
                if (event.level == "alert" && !BuddyState.ui.value.onCall) mouth.speak(event.text)
            }
            is ServerEvent.Whisper -> {
                val label = when (event.kind) {
                    "translation" -> "Translation: "
                    "about_you" -> "About you: "
                    "correction" -> "Fact check: "
                    "plan" -> "Reminder? "
                    "answer" -> "Say this: "
                    else -> ""
                }
                // After a "let me think" answer, a follow-up question needs no "Hey Buddy".
                if (event.kind == "answer") answeringRoom = true
                BuddyState.add(Line(label + event.text, Speaker.WHISPER))
                mouth.speak(event.text, quiet = true)
            }
            is ServerEvent.Error -> {
                BuddyState.add(Line(event.text, Speaker.ERROR))
                mouth.speak(event.text)
            }
        }
    }

    // --- talking and listening -------------------------------------------

    /** Approve or Decline: answers Buddy's question for you, like saying it. */
    fun answerApproval(yes: Boolean) {
        if (BuddyState.ui.value.approval == null) return
        sayToBuddy(if (yes) "Yes, go ahead." else "No, don't do it.")
    }

    /** Something you said or typed, for Buddy. via "room": heard through Listen-in ("Hey Buddy, ..."),
     *  where anyone nearby could have said it, so the server won't take it as an approval. */
    private var lastSaid = "" to 0L

    fun sayToBuddy(text: String, via: String = "user") {
        // The same words twice within 3 s (two recognisers, or one clip heard twice): show and send once.
        val now = android.os.SystemClock.elapsedRealtime()
        if (text.trim().equals(lastSaid.first, ignoreCase = true) && now - lastSaid.second < 3_000) return
        lastSaid = text.trim() to now
        if (via != "room") answeringRoom = false
        if (BuddyState.ui.value.approval != null) {  // any answer settles the question
            BuddyState.update { it.copy(approval = null) }
            Notes.clearApproval(this)
        }
        mouth.stop()
        muted = false
        replyOpen = false
        LocationShare.maybeSend(this)  // "near me" should mean where you are now
        BuddyState.add(Line(text, Speaker.YOU))
        if (!send(JSONObject().put("type", "user").put("text", text).put("via", via))) {
            mouth.speak("I can't reach your server right now. Check Tailscale, then say it again.")
        }
    }

    /** You started talking over Buddy: stop speaking and drop the rest of that reply. */
    fun interrupt() {
        mouth.stop()
        muted = true
        replyOpen = false
        client?.send(JSONObject().put("type", "interrupt"))
    }

    fun startListening(mode: Mode) {
        if (BuddyState.ui.value.onCall) {
            BuddyState.add(Line("You're on a call. I'll be back when it ends.", Speaker.ERROR))
            return
        }
        if (ears.active) stopListening()
        activeMode = mode
        BuddyState.update { it.copy(mode = mode) }
        BuddyTile.update(this)
        if (mode == Mode.TALK) useEarbudMic(prefs.earbudMic) else startListenMic()
        val language = if (mode == Mode.LISTEN_IN) prefs.roomLanguage
            else prefs.talkLanguage.ifEmpty { Locale.getDefault().toLanguageTag() }
        ears.start(language)
        liveHello()
        if (ears === phoneEars && (prefs.handsFree || mode == Mode.LISTEN_IN) && !whisperNoteShown) {
            whisperNoteShown = true
            BuddyState.add(Line(
                if (whisperOnServer) "Listening with the phone's speech recognition, which beeps each time it " +
                    "restarts. Settings → Speech recognition → Automatic or Server uses your server and never beeps."
                else "Listening with the phone's speech recognition, which beeps each time it restarts. To stop " +
                    "that, install Whisper on your server (sudo bash /opt/buddy/deploy/whisper.sh); Automatic " +
                    "then uses it.", Speaker.ERROR))
        }
    }

    private var whisperNoteShown = false
    private var resumeAfterEnrol: Mode? = null

    /** Settings -> Teach Buddy my voice: record each sentence (5 s) and send it; the server makes the voiceprint. */
    fun teachVoice(consent: String = "") {
        val sentences = BuddyState.ui.value.voiceSentences
        if (sentences.isEmpty() || BuddyState.ui.value.enrollStep >= 0) return
        resumeAfterEnrol = if (ears.active) activeMode else null
        stopListening()
        if (activeMode == Mode.TALK || resumeAfterEnrol == null) useEarbudMic(prefs.earbudMic)  // the mic Talk uses
        BuddyState.update { it.copy(enrollStep = 0, enrollResult = null) }
        send(JSONObject().put("type", "voice_enroll_start").put("consent", consent))  // the consent screen's I agree
        Thread {
            for ((i, _) in sentences.withIndex()) {
                BuddyState.update { it.copy(enrollStep = i) }
                Thread.sleep(1_200)  // time to read the sentence before speaking
                val pcm = recordSeconds(5)
                if (pcm == null) {
                    BuddyState.update { it.copy(enrollStep = -1, enrollResult = "Couldn't open the microphone.") }
                    return@Thread
                }
                client?.send(JSONObject().put("type", "voice_enroll").put("index", i).put("total", sentences.size)
                    .put("pcm", android.util.Base64.encodeToString(pcm, android.util.Base64.NO_WRAP)))
            }
            BuddyState.update { it.copy(enrollStep = sentences.size) }  // the server answers with voice_enrolled
            main.post { useEarbudMic(false) }
        }.start()
    }

    @android.annotation.SuppressLint("MissingPermission") // the app only runs with the microphone allowed
    private fun recordSeconds(seconds: Int): ByteArray? {
        val rate = 16_000
        val source = if (earbudMicOn) android.media.MediaRecorder.AudioSource.VOICE_COMMUNICATION
            else android.media.MediaRecorder.AudioSource.VOICE_RECOGNITION
        val recorder = runCatching {
            android.media.AudioRecord(source, rate, android.media.AudioFormat.CHANNEL_IN_MONO,
                android.media.AudioFormat.ENCODING_PCM_16BIT, rate * 2)
        }.getOrNull() ?: return null
        if (recorder.state != android.media.AudioRecord.STATE_INITIALIZED) return null
        val out = ByteArray(rate * 2 * seconds)
        recorder.startRecording()
        var read = 0
        while (read < out.size) {
            val n = recorder.read(out, read, out.size - read)
            if (n <= 0) break
            read += n
        }
        recorder.stop()
        recorder.release()
        return out.copyOf(read)
    }

    fun setVoice(on: Boolean? = null, forget: Boolean = false) {
        val msg = JSONObject().put("type", "voice_set")
        if (forget) msg.put("forget", true) else msg.put("on", on == true)
        send(msg)
    }

    private var pendingMode: Mode? = null

    private fun applyPendingMode() {
        val mode = pendingMode ?: return
        pendingMode = null
        if (mouth.speaking) { pendingMode = mode; return }
        if (ears.active && activeMode == mode) return
        startListening(mode)
    }
    @Volatile private var phoneUntil = 0L
    private val limitTimer = android.os.Handler(android.os.Looper.getMainLooper())

    /** Groq's free limit is used up: Talk switches to the phone's recognizer, and back when it resets. */
    private fun speechLimit(seconds: Long) {
        if (prefs.speechEngine != "auto") return  // you chose an engine yourself: keep it
        if (BuddyState.ui.value.voiceOn) return  // voice match needs the audio on the server: stay there
        val wait = seconds.coerceIn(60L, 24 * 3600L) * 1000
        val first = android.os.SystemClock.elapsedRealtime() >= phoneUntil
        phoneUntil = android.os.SystemClock.elapsedRealtime() + wait
        if (first) {
            val until = java.text.DateFormat.getTimeInstance(java.text.DateFormat.SHORT)
                .format(java.util.Date(System.currentTimeMillis() + wait))
            BuddyState.add(Line("The fast speech recognition is at its free limit, so I'm using your phone's " +
                "until about $until, then I'll switch back.", Speaker.ERROR))
        }
        if (serverEars.active && activeMode == Mode.TALK) startListening(Mode.TALK)  // swap ears now
        limitTimer.removeCallbacksAndMessages(null)
        limitTimer.postDelayed({
            if (phoneEars.active && activeMode == Mode.TALK) startListening(Mode.TALK)  // back to the server
        }, wait + 1_000)
    }

    fun stopListening() {
        if (ears.active && activeMode == Mode.LISTEN_IN) {
            client?.send(JSONObject().put("type", "ambient_stop"))
        }
        ears.stop()
        stopListenMic()
        useEarbudMic(false)
    }

    // --- Listen-in microphone: automatic follows the phone in and out of a pocket ---------
    private var inPocket = false
    private val proximity = object : SensorEventListener {
        override fun onSensorChanged(event: SensorEvent) {
            val near = event.values[0] < event.sensor.maximumRange.coerceAtMost(5f)
            pocketTimer.removeCallbacksAndMessages(null)
            if (near == inPocket) return
            // In a pocket the phone's mic is muffled: hear the room through the headset instead (the only
            // time Listen-in uses it). Wait 3 s first, so a hand passing over the sensor doesn't flip it.
            pocketTimer.postDelayed({
                inPocket = near
                if (ears.active && activeMode == Mode.LISTEN_IN && prefs.listenMic == "auto") {
                    pocketSwitch = true
                    startListening(Mode.LISTEN_IN)  // reopens the mic with the right input
                    pocketSwitch = false
                }
            }, 3_000)
        }

        override fun onAccuracyChanged(sensor: Sensor?, accuracy: Int) {}
    }

    private val pocketTimer = android.os.Handler(android.os.Looper.getMainLooper())
    private var pocketSwitch = false  // reopening the mic for a pocket change: keep the sensor running

    private fun startListenMic() {
        when (prefs.listenMic) {
            "earbuds" -> useEarbudMic(true)
            "phone" -> useEarbudMic(false)
            else -> {
                val sensors = getSystemService(SensorManager::class.java)
                val sensor = sensors?.getDefaultSensor(Sensor.TYPE_PROXIMITY)
                if (sensor == null) {
                    useEarbudMic(false)
                } else {
                    sensors?.registerListener(proximity, sensor, SensorManager.SENSOR_DELAY_NORMAL)
                    useEarbudMic(inPocket)
                }
            }
        }
    }

    private fun stopListenMic() {
        if (pocketSwitch) return
        pocketTimer.removeCallbacksAndMessages(null)
        getSystemService(SensorManager::class.java)?.unregisterListener(proximity)
    }

    /** One button does the obvious thing: interrupt Buddy, or start/stop listening. */
    fun toggle() {
        when {
            mouth.speaking -> {
                interrupt()
                if (!ears.active) startListening(BuddyState.ui.value.mode)
            }
            ears.active -> stopListening()
            else -> startListening(BuddyState.ui.value.mode)
        }
    }

    // --- earbuds in: Buddy starts by itself -------------------------------------

    private var autoStarted = false
    private val headsets = object : AudioDeviceCallback() {
        override fun onAudioDevicesAdded(addedDevices: Array<out AudioDeviceInfo>) {
            if (addedDevices.any { it.isSink && it.type in HEADSET_TYPES }) earbudsIn()
        }

        override fun onAudioDevicesRemoved(removedDevices: Array<out AudioDeviceInfo>) {
            if (removedDevices.any { it.type in HEADSET_TYPES } && !headsetConnected()) earbudsOut()
        }
    }

    private fun headsetConnected(): Boolean =
        getSystemService(AudioManager::class.java).getDevices(AudioManager.GET_DEVICES_OUTPUTS)
            .any { it.type in HEADSET_TYPES }

    private fun earbudsIn() {
        if (ears.active || BuddyState.ui.value.onCall) return
        val mode = when (prefs.earbudsStart) {
            "listen" -> Mode.LISTEN_IN
            "talk" -> Mode.TALK
            else -> return
        }
        autoStarted = true
        startListening(mode)
        mouth.speak(if (mode == Mode.LISTEN_IN) "I'm here. Say hey Buddy when you need me." else "I'm listening.", quiet = true)
    }

    private fun earbudsOut() {
        if (autoStarted && ears.active) stopListening()
        autoStarted = false
        wakeArmed = false
    }

    // --- "Hey Buddy": talk to Buddy from Listen-in, no tapping ----------------

    private var wakeArmed = false
    private var answeringRoom = false   // Buddy's current reply answers a "Hey Buddy" request
    private var followUpUntil = 0L
    private val FOLLOW_UP_MS = 30_000L  // a natural pause to think before answering back

    /** The words after "Hey Buddy", "" for the wake phrase alone, or null if it wasn't said. */
    /** After an answer: the next 30 seconds need no "Hey Buddy"; the screen says so. */
    private fun openConversation() {
        followUpUntil = android.os.SystemClock.elapsedRealtime() + FOLLOW_UP_MS
        BuddyState.update { it.copy(conversationOpen = true) }
        main.removeCallbacks(closeConversation)
        main.postDelayed(closeConversation, FOLLOW_UP_MS)
    }

    private val closeConversation = Runnable {
        if (android.os.SystemClock.elapsedRealtime() >= followUpUntil) {
            BuddyState.update { it.copy(conversationOpen = false) }
        }
    }

    private fun afterWakePhrase(text: String): String? =
        WAKE_PHRASE.find(text.trim())?.groupValues?.get(1)?.trim()
            ?: WAKE_AT_END.find(text.trim())?.groupValues?.get(1)?.trim()
            ?: WAKE_ML.find(text.trim())?.groupValues?.get(1)?.trim()
            ?: WAKE_ML_AT_END.find(text.trim())?.groupValues?.get(1)?.trim()

    private var speechEndedAt = 0L

    /** Buddy's own voice coming back through the mic (loudspeaker): what it just said, heard again. */
    private fun ownEcho(text: String): Boolean {
        if (headsetConnected()) return false
        if (mouth.speaking) { Diag.event("speech", "echo_dropped"); return true }
        if (android.os.SystemClock.elapsedRealtime() - speechEndedAt > 2_500) return false
        val heardWords = words(text)
        if (heardWords.isEmpty()) return false
        val said = mouth.recentlySaid.flatMap { words(it) }.toSet()
        return heardWords.count { it in said } >= heardWords.size * 0.6
    }

    private fun words(text: String): List<String> =
        text.lowercase().split(Regex("[^\\p{L}\\p{N}']+")).filter { it.length > 1 }

    private fun heard(text: String, final: Boolean) {
        if (ownEcho(text)) return
        if (final) voiceTrace?.let { t ->  // the phone recognizer's text (the server's is noted on arrival)
            if (t.heardAt == 0L) { t.heardAt = android.os.SystemClock.elapsedRealtime(); missWatch.removeCallbacksAndMessages(null) }
        }
        if (activeMode == Mode.LISTEN_IN && final) {
            if (CHECK_IN.matches(text.trim())) {
                wakeArmed = true
                mouth.speak("Yes, I'm listening.", quiet = true)
                return
            }
            // Just after "Hey Buddy" (and a pause) the next words are the request. In the follow-up window after an
            // answer, no: the server judges each line in context, so a chat with someone nearby doesn't become a
            // string of messages to Buddy.
            val request = if (wakeArmed) afterWakePhrase(text) ?: text else afterWakePhrase(text)
            when {
                request == null -> Unit
                request.isEmpty() -> { wakeArmed = true; mouth.speak("Yeah?", quiet = true); return }
                else -> {
                    wakeArmed = false
                    followUpUntil = 0L
                    BuddyState.update { it.copy(conversationOpen = false) }
                    answeringRoom = true
                    sayToBuddy(request, via = "room")
                    return
                }
            }
        }
        if (activeMode == Mode.LISTEN_IN) {
            // Other people talking: the server decides whether to whisper. Never barge in.
            if (final) {
                client?.send(
                    JSONObject().put("type", "ambient").put("text", text).put("lang", ears.currentLanguage)
                )
            }
            return
        }
        // Barge-in needs a few words, so a cough or Buddy's own voice doesn't trigger it.
        if (!final && mouth.speaking && text.split(Regex("\\s+")).size >= 3) interrupt()
        if (final) {
            // Only getting Buddy's attention ("Hey Buddy", "bro", "listen to me"): answer "Yeah?" and keep the mic
            // on for the real request, instead of spending the tap on the wake words.
            val t = text.trim()
            if (CHECK_IN.matches(t) || LISTEN_ME.matches(t) || afterWakePhrase(t)?.isEmpty() == true) {
                mouth.speak("Yeah?", quiet = true)
                return
            }
            sayToBuddy(text)
            if (!prefs.handsFree) stopListening()
        }
    }

    // --- calls -----------------------------------------------------------

    private fun callChanged(inCall: Boolean) {
        if (inCall == BuddyState.ui.value.onCall) return
        BuddyState.update { it.copy(onCall = inCall) }
        if (inCall) {
            resumeAfterCall = if (ears.active) activeMode else null
            stopListening()
            mouth.stop()
        } else {
            resumeAfterCall?.let { startListening(it) }
            resumeAfterCall = null
        }
        refreshNotification()
    }

    // --- audio routing ---------------------------------------------------

    /** Hear you through the earbud mic (Bluetooth headset mode). Off: the phone's mic. */
    /** True while the earbud microphone is the one listening. */
    @Volatile
    private var earbudMicOn = false

    private var earbudNoteAt = 0L

    private fun useEarbudMic(on: Boolean) {
        val audio = getSystemService(AudioManager::class.java)
        if (!on) {
            if (earbudMicOn || calls.buddyOwnsMode) useEarbudMicOff(audio)
            earbudMicOn = false
            return
        }
        if (earbudMicOn) return  // already on
        val device = audio.availableCommunicationDevices.firstOrNull {
            it.type == AudioDeviceInfo.TYPE_BLUETOOTH_SCO || it.type == AudioDeviceInfo.TYPE_BLE_HEADSET
        }
        if (device == null) {
            // Only worth saying with earbuds connected (their mic isn't available), and not every time.
            if (headsetConnected() && System.currentTimeMillis() - earbudNoteAt > 30 * 60_000L) {
                earbudNoteAt = System.currentTimeMillis()
                BuddyState.add(Line("Your earbuds' microphone isn't available, so I'm using the phone's.", Speaker.ERROR))
            }
            return
        }
        // Bluetooth earbud mics only work in voice-call mode: switch to it (our own
        // call detector knows it's us), then send the microphone to the earbuds.
        if (audio.mode != AudioManager.MODE_IN_COMMUNICATION) {
            calls.buddyOwnsMode = true
            audio.mode = AudioManager.MODE_IN_COMMUNICATION
        }
        earbudMicOn = audio.setCommunicationDevice(device)
        if (!earbudMicOn) {
            BuddyState.add(Line("The earbuds wouldn't share their microphone, so I'm using the phone's.", Speaker.ERROR))
            useEarbudMicOff(audio)
        }
    }

    private fun useEarbudMicOff(audio: AudioManager) {
        audio.clearCommunicationDevice()
        if (calls.buddyOwnsMode) {
            audio.mode = AudioManager.MODE_NORMAL
            calls.buddyOwnsMode = false
        }
    }

    // --- foreground notification -----------------------------------------

    private fun goForeground(): Boolean = try {
        startForeground(
            Notes.STATUS_ID,
            Notes.status(this, statusText()),
            ServiceInfo.FOREGROUND_SERVICE_TYPE_MICROPHONE,
        )
        foreground = true
        BuddyState.update { it.copy(running = true) }
        true
    } catch (e: Exception) {
        // Android only allows starting a microphone service while Buddy is on screen.
        Log.w(TAG, "Could not start in the foreground", e)
        stopSelf()
        false
    }

    private fun statusText(): String {
        val ui = BuddyState.ui.value
        return when {
            ui.onCall -> "Paused for your call"
            ui.listening && activeMode == Mode.LISTEN_IN -> "Listening to the room"
            ui.listening -> "Listening to you"
            ui.online -> "Connected. Tap your earbud to talk."
            else -> ui.connection.replaceFirstChar { it.uppercase() }
        }
    }

    private fun refreshNotification() {
        if (!foreground) return
        getSystemService(NotificationManager::class.java)
            .notify(Notes.STATUS_ID, Notes.status(this, statusText()))
    }

    private fun shutDown() {
        stopListening()
        mouth.stop()
        client?.close()
        client = null
        BuddyState.update { it.copy(online = false, connection = "stopped") }
        stopForeground(STOP_FOREGROUND_REMOVE)
        foreground = false
        stopSelf()
    }
}

/** The first card's https link in a nudge's cards (JSON), if any. */
private fun firstLink(cards: String?): String? = runCatching {
    JSONArray(cards ?: return null).optJSONObject(0)?.optString("url")?.takeIf { it.startsWith("https://") }
}.getOrNull()
