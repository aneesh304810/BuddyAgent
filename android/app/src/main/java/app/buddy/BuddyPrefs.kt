package app.buddy

import android.content.Context
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.Base64
import java.security.KeyStore
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

/** Buddy's settings on the phone. The server token is encrypted with a key held in the Android Keystore. */
class BuddyPrefs(context: Context) {
    private val prefs = context.getSharedPreferences("buddy", Context.MODE_PRIVATE)

    var link: ServerLink?
        get() {
            val base = prefs.getString("server", null) ?: return null
            val token = prefs.getString("token", null)?.let(TokenCipher::decrypt) ?: return null
            return ServerLink(base, token)
        }
        set(value) {
            prefs.edit()
                .putString("server", value?.baseUrl)
                .putString("token", value?.token?.let(TokenCipher::encrypt))
                .apply()
        }

    /** Replies spoken in the voice Buddy uses on phone calls (made on the server by ElevenLabs); off: the phone's. */
    var naturalVoice: Boolean
        get() = prefs.getBoolean("naturalVoice", false)
        set(value) = prefs.edit().putBoolean("naturalVoice", value).apply()

    /** Talk mode: keep listening after each reply instead of one question per tap. */
    var handsFree: Boolean
        get() = prefs.getBoolean("handsFree", true)
        set(value) = prefs.edit().putBoolean("handsFree", value).apply()

    /** Listen-in mode: the language people around you are speaking. */
    var roomLanguage: String
        get() = prefs.getString("roomLanguage", AUTO_LANGUAGE) ?: AUTO_LANGUAGE
        set(value) = prefs.edit().putString("roomLanguage", value).apply()

    /** Talk mode: hear you through the earbud microphone instead of the phone's. */
    /** Diagnostics: events and measurements (never audio or words) for finding what makes Buddy slow or deaf. */
    var diagnostics: Boolean
        get() = prefs.getBoolean("diagnostics", true)
        set(value) = prefs.edit().putBoolean("diagnostics", value).apply()

    /** True while the listening service runs: still true at its next start = Android stopped it. */
    var serviceAlive: Boolean
        get() = prefs.getBoolean("serviceAlive", false)
        set(value) = prefs.edit().putBoolean("serviceAlive", value).apply()

    var earbudMic: Boolean
        get() = prefs.getBoolean("earbudMic", true)  // with earbuds in, hear you through them
        set(value) = prefs.edit().putBoolean("earbudMic", value).apply()

    /** Listen-in microphone: "auto" (earbuds while the phone is in a pocket), "phone" or "earbuds". */
    var listenMic: String
        get() = prefs.getString("listenMic", null)
            ?: if (prefs.getBoolean("earbudMicListenIn", false)) "earbuds" else "auto"
        set(value) = prefs.edit().putString("listenMic", value).apply()

    /** The redesign's five destinations (Home, Health, Money, Explore, Profile); off: the earlier five places. */
    var navV2: Boolean
        get() = prefs.getBoolean("nav_v2", true)
        set(value) = prefs.edit().putBoolean("nav_v2", value).apply()

    /** The app's look: "system" (follow the phone, the default), "light" or "dark" ("default" from earlier
     *  versions means dark, kept for owners who chose it). */
    var theme: String
        get() = prefs.getString("theme", Theme.SYSTEM) ?: Theme.SYSTEM
        set(value) = prefs.edit().putString("theme", value).apply()

    /** When earbuds connect: "listen" (Listen-in, say "Hey Buddy" to talk), "talk" or "off". */
    var earbudsStart: String
        get() = prefs.getString("earbudsStart", "listen") ?: "listen"
        set(value) = prefs.edit().putString("earbudsStart", value).apply()

    /** Speech recognition: "auto" (phone while the screen is on, your server's Whisper when it's off),
     *  "phone" (Google's) or "server" (Whisper on your server). */
    var speechEngine: String
        get() = prefs.getString("speechEngine", "auto") ?: "auto"
        set(value) = prefs.edit().putString("speechEngine", value).apply()

    /** Send the phone's location to your server when Buddy is used, for "near me" searches. */
    var shareLocation: Boolean
        get() = prefs.getBoolean("shareLocation", false)
        set(value) = prefs.edit().putBoolean("shareLocation", value).apply()

    /** How this phone is labelled on the server, e.g. "Fold 8" or "Work phone". */
    var deviceName: String
        get() = prefs.getString("deviceName", "") ?: ""
        set(value) = prefs.edit().putString("deviceName", value.trim()).apply()

    /** Buddy's voice: a text-to-speech voice name, or "" for the phone's default. */
    var voiceName: String
        get() = prefs.getString("voiceName", "") ?: ""
        set(value) = prefs.edit().putString("voiceName", value).apply()

    /** The language(s) you talk to Buddy in: a tag ("en-US"), or "auto:ml-IN,en-IN" to switch between them. */
    var talkLanguage: String
        get() = prefs.getString("talkLanguage", "") ?: ""
        set(value) = prefs.edit().putString("talkLanguage", value).apply()

    /** Automatic speech prefers Whisper until this time (epoch ms): set when you spoke another language than
     *  English, or Buddy had to learn a misheard word (the phone's recognizer got it wrong). */
    var whisperUntil: Long
        get() = prefs.getLong("whisperUntil", 0L)
        set(value) = prefs.edit().putLong("whisperUntil", value).apply()

    /** How fast Buddy speaks: 0.7 (slow) to 1.4 (fast); 1.0 is normal. */
    var voiceRate: Float
        get() = prefs.getFloat("voiceRate", 1.0f)
        set(value) = prefs.edit().putFloat("voiceRate", value.coerceIn(0.6f, 1.6f)).apply()

    /** How long a pause means "I've finished": short (fast talkers), normal, long (for thinking pauses). */
    var pauses: String
        get() = prefs.getString("pauses", "normal") ?: "normal"
        set(value) = prefs.edit().putString("pauses", value).apply()

    /** The phone's own noise suppressor on what's sent to your server's speech recognition. */
    var noiseSuppress: Boolean
        get() = prefs.getBoolean("noiseSuppress", false)
        set(value) = prefs.edit().putBoolean("noiseSuppress", value).apply()

    /** Closing the phone with a headset on switches Talk to Listen-in (and back when opened). */
    var closedListenIn: Boolean
        get() = prefs.getBoolean("closedListenIn", true)
        set(value) = prefs.edit().putBoolean("closedListenIn", value).apply()

    /** Silence the beep the phone's speech recognition makes each time it starts listening again. */
    var muteListenBeep: Boolean
        get() = prefs.getBoolean("muteListenBeep", true)
        set(value) = prefs.edit().putBoolean("muteListenBeep", value).apply()

    /** The phone's recogniser as in 0.3.36: one language, no switching, no name hints. On by default:
     *  the extras made some phones' recognisers error, retry and beep. Off = "Advanced phone recognition". */
    var simpleRecognition: Boolean
        get() = prefs.getBoolean("simpleRecognition2", true)
        set(value) = prefs.edit().putBoolean("simpleRecognition2", value).apply()

    /** True while Buddy has media muted for that beep (so a crash mid-mute is undone next start). */
    var beepMuted: Boolean
        get() = prefs.getBoolean("beepMuted", false)
        set(value) = prefs.edit().putBoolean("beepMuted", value).apply()

    /** Silence, in ms, that ends what you're saying (from [pauses]). */
    val endSilenceMs: Long
        get() = when (pauses) { "short" -> 600L; "long" -> 1600L; else -> 1000L }

    /** Send this phone's calendars to Buddy. */
    var shareCalendar: Boolean
        get() = prefs.getBoolean("shareCalendar", false)
        set(value) = prefs.edit().putBoolean("shareCalendar", value).apply()

    /** Work (Exchange/Outlook) calendars: send only busy times, never titles. */
    var workBusyOnly: Boolean
        get() = prefs.getBoolean("workBusyOnly", true)
        set(value) = prefs.edit().putBoolean("workBusyOnly", value).apply()
}

private object TokenCipher {
    private const val ALIAS = "buddy-token"
    private const val TRANSFORM = "AES/GCM/NoPadding"
    private const val IV_BYTES = 12

    private fun key(): SecretKey {
        val store = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
        (store.getKey(ALIAS, null) as? SecretKey)?.let { return it }
        val generator = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore")
        generator.init(
            KeyGenParameterSpec.Builder(
                ALIAS,
                KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT,
            )
                .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
                .build()
        )
        return generator.generateKey()
    }

    fun encrypt(plain: String): String {
        val cipher = Cipher.getInstance(TRANSFORM)
        cipher.init(Cipher.ENCRYPT_MODE, key())
        val sealed = cipher.iv + cipher.doFinal(plain.toByteArray(Charsets.UTF_8))
        return Base64.encodeToString(sealed, Base64.NO_WRAP)
    }

    fun decrypt(stored: String): String? = runCatching {
        val bytes = Base64.decode(stored, Base64.NO_WRAP)
        val cipher = Cipher.getInstance(TRANSFORM)
        cipher.init(Cipher.DECRYPT_MODE, key(), GCMParameterSpec(128, bytes, 0, IV_BYTES))
        String(cipher.doFinal(bytes, IV_BYTES, bytes.size - IV_BYTES), Charsets.UTF_8)
    }.getOrNull()
}
