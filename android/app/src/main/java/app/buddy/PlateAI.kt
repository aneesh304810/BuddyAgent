package app.buddy

import android.graphics.Bitmap
import android.graphics.Matrix
import com.google.mlkit.genai.common.DownloadStatus
import com.google.mlkit.genai.common.FeatureStatus
import com.google.mlkit.genai.prompt.Generation
import com.google.mlkit.genai.prompt.GenerativeModel
import com.google.mlkit.genai.prompt.ImagePart
import com.google.mlkit.genai.prompt.TextPart
import com.google.mlkit.genai.prompt.generateContentRequest
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlinx.coroutines.withTimeout

/**
 * Scan food → Dish → What's on my plate?: the phone's own AI (Gemini Nano, run by Android's AICore through ML Kit's
 * Prompt API) names each food on the plate and guesses its grams from one camera frame, on the phone. The picture is
 * never kept or sent: only the names and grams (PlateRead) go to the owner's server, where USDA's numbers and the
 * verdict are worked out by code. Not every phone has it, and image input is an early (beta) Google feature: when it
 * isn't there, Dish keeps the foods the owner taught (DishTeach.kt).
 */
object PlateAI {
    enum class State { READY, DOWNLOADABLE, DOWNLOADING, UNAVAILABLE }

    private const val MAX_SIDE = 1024f   // the frame is made smaller before the AI sees it
    private const val TIMEOUT_MS = 60_000L

    @Volatile private var model: GenerativeModel? = null

    private fun client(): GenerativeModel = model ?: Generation.getClient().also { model = it }

    /** Whether this phone can run it now, can download it, is downloading it, or doesn't offer it. */
    suspend fun state(): State = runCatching {
        when (client().checkStatus()) {
            FeatureStatus.AVAILABLE -> State.READY
            FeatureStatus.DOWNLOADABLE -> State.DOWNLOADABLE
            FeatureStatus.DOWNLOADING -> State.DOWNLOADING
            else -> State.UNAVAILABLE
        }
    }.getOrDefault(State.UNAVAILABLE)

    /** Google's one-time download of the phone's AI (over the phone's own connection). [progress]: bytes so far. */
    suspend fun download(progress: (Long) -> Unit): Boolean {
        var done = false
        runCatching {
            client().download().collect { status ->
                if (status is DownloadStatus.DownloadProgress) progress(status.totalBytesDownloaded.toLong())
                if (status is DownloadStatus.DownloadCompleted) done = true
                Unit
            }
        }
        return done
    }

    /** The foods on the plate in this frame, with grams. Throws when the phone's AI can't answer just now. */
    suspend fun read(frame: Bitmap, rotation: Int): List<PlateFood> {
        val photo = withContext(Dispatchers.Default) { upright(frame, rotation) }
        val response = withTimeout(TIMEOUT_MS) {
            client().generateContent(
                generateContentRequest(ImagePart(photo), TextPart(PlateRead.PROMPT)) {
                    temperature = 0.1f  // the same plate read the same way
                    topK = 10
                },
            )
        }
        return PlateRead.parse(response.candidates.firstOrNull()?.text.orEmpty())
    }

    /** Let go of the phone's AI (the screen closed). */
    fun close() {
        val m = model
        model = null
        runCatching { (m as? AutoCloseable)?.close() }
    }

    private fun upright(frame: Bitmap, rotation: Int): Bitmap {
        val scale = minOf(1f, MAX_SIDE / maxOf(frame.width, frame.height))
        val turn = Matrix().apply {
            postScale(scale, scale)
            postRotate(rotation.toFloat())
        }
        return Bitmap.createBitmap(frame, 0, 0, frame.width, frame.height, turn, true)
    }
}
