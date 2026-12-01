package app.buddy

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import okhttp3.OkHttpClient
import okhttp3.Request
import org.json.JSONObject
import java.util.Locale
import java.util.concurrent.TimeUnit
import kotlin.math.abs

/** The paper portfolio on Home (portfolio.py, /api/portfolio?view=card): the $100,000 of pretend money. */
data class PortfolioCard(
    val value: Double, val startedWith: Double, val change: Double, val today: Double,
    val vsSp500: Double?, val positions: Int, val top: List<Pair<String, Double>>,
)

object PortfolioApi {
    private val http = OkHttpClient.Builder().callTimeout(15, TimeUnit.SECONDS).build()

    /** Read the card. Any failure gives no card: Home never waits on this. */
    suspend fun load(link: ServerLink): PortfolioCard? = withContext(Dispatchers.IO) {
        try {
            val request = Request.Builder().url(link.baseUrl + "/api/portfolio?view=card")
                .header("Authorization", "Bearer ${link.token}").build()
            http.newCall(request).execute().use { r ->
                if (!r.isSuccessful) return@use null
                val o = JSONObject(r.body?.string().orEmpty()).optJSONObject("card") ?: return@use null
                if (!o.has("value")) return@use null
                val top = o.optJSONArray("top")
                PortfolioCard(
                    value = o.optDouble("value"), startedWith = o.optDouble("started_with", 100000.0),
                    change = o.optDouble("change", 0.0), today = o.optDouble("today", 0.0),
                    vsSp500 = if (o.isNull("vs_sp500") || !o.has("vs_sp500")) null else o.optDouble("vs_sp500"),
                    positions = o.optInt("positions"),
                    top = (0 until (top?.length() ?: 0)).mapNotNull { i ->
                        top?.optJSONObject(i)?.let { it.optString("symbol") to it.optDouble("change", 0.0) }
                    },
                )
            }
        } catch (e: Exception) {
            null
        }
    }
}

private fun dollars(v: Double): String = "$" + String.format(Locale.US, "%,.0f", abs(v))
private fun signed(v: Double): String = (if (v > 0) "+" else if (v < 0) "−" else "") + dollars(v)
private fun percent(v: Double): String =
    (if (v > 0) "+" else if (v < 0) "−" else "") + String.format(Locale.US, "%.1f%%", abs(v * 100))
private fun tone(v: Double): Color = if (v > 0) Pal.good else if (v < 0) Pal.bad else Pal.dim

/** The portfolio card next to the quick actions: its value, today's change and since the start; tap opens it. */
@Composable
fun PortfolioTile(card: PortfolioCard, slim: Boolean = false, onOpen: () -> Unit) {
    val shape = RoundedCornerShape(14.dp)
    Column(
        Modifier.fillMaxWidth().padding(bottom = if (slim) 8.dp else 0.dp).heightIn(min = 48.dp).clip(shape)
            .background(Pal.panel).border(1.dp, Pal.track, shape)
            .clickable(role = Role.Button, onClick = onOpen).padding(horizontal = 12.dp, vertical = 8.dp),
    ) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            GlyphIcon(Glyph.CHART, Pal.link, 18.dp)
            Spacer(Modifier.width(6.dp))
            Text("My portfolio · paper", color = Pal.dim, fontSize = 12.sp)
        }
        Row(verticalAlignment = Alignment.Bottom, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            Text(dollars(card.value), color = Pal.text, fontSize = 18.sp, fontWeight = FontWeight.SemiBold)
            Text(percent(card.change), color = tone(card.change), fontSize = 14.sp)
            Text("${signed(card.today)} today", color = tone(card.today), fontSize = 13.sp, maxLines = 1)
        }
        if (!slim) {
            val vs = card.vsSp500
            Text(
                "${card.positions} positions" + (if (vs != null) " · ${signed(vs)} vs the S&P 500" else "") +
                    " · started with ${dollars(card.startedWith)}",
                color = Pal.dim, fontSize = 12.sp, maxLines = 2, overflow = TextOverflow.Ellipsis,
            )
            if (card.top.isNotEmpty()) {
                Row(Modifier.padding(top = 4.dp), horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                    card.top.forEach { (symbol, change) ->
                        Text("$symbol ${percent(change)}", color = tone(change), fontSize = 12.sp, maxLines = 1)
                    }
                }
            }
        }
    }
}
