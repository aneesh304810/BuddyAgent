package app.buddy

import kotlinx.coroutines.launch
import androidx.lifecycle.lifecycleScope
import android.Manifest
import android.annotation.SuppressLint
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.PowerManager
import android.provider.Settings
import androidx.activity.ComponentActivity
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.compose.BackHandler
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.scale
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.text.LinkAnnotation
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.TextLinkStyles
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.font.FontStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextDecoration
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.text.withLink
import androidx.compose.ui.text.withStyle
import androidx.compose.animation.animateColorAsState
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Button
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.Icon
import androidx.compose.material3.FilterChip
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.RadioButton
import androidx.compose.material3.Slider
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.core.app.NotificationManagerCompat

/** Languages people around you might speak, for Listen-in. South America first. */
val ROOM_LANGUAGES = listOf(
    AUTO_LANGUAGE to "Automatic (Buddy works it out)",
    "es-419" to "Spanish (Latin America)",
    "pt-BR" to "Portuguese (Brazil)",
    "es-ES" to "Spanish (Spain)",
    "en-US" to "English",
    "fr-FR" to "French",
    "de-DE" to "German",
    "it-IT" to "Italian",
    "zh-CN" to "Chinese (Mandarin)",
    "ja-JP" to "Japanese",
    "ko-KR" to "Korean",
    "ar-SA" to "Arabic",
    "ru-RU" to "Russian",
    "tl-PH" to "Filipino",
    "kn-IN" to "Kannada",
    "te-IN" to "Telugu",
    "bn-IN" to "Bengali",
    "gu-IN" to "Gujarati",
    "pa-IN" to "Punjabi",
    "ur-IN" to "Urdu",
    "hi-IN" to "Hindi",
    "ml-IN" to "Malayalam",
    "mr-IN" to "Marathi",
    "ta-IN" to "Tamil",
)

private val Ink: Color get() = Pal.bg
private val Panel: Color get() = Pal.panel
private val Accent: Color get() = Pal.accent
private val Listening: Color get() = Pal.listening
private val Talking: Color get() = Pal.talking
private val Thinking: Color get() = Pal.thinking  // the question arrived; Buddy is working on it
private val Muted: Color get() = Pal.dim

/** What fills the screen below the header. */
sealed interface Screen {
    data object Talk : Screen
    data object Settings : Screen
    data object Reports : Screen
    data object Insights : Screen
    data object Library : Screen
    data object Dashboard : Screen
    data object News : Screen
    data object Investments : Screen
    data object Deals : Screen
    data object Alerts : Screen
    data object Security : Screen
    data object Health : Screen     // your own health numbers, the plan, habits and meals (web/health.html)
    data object Groceries : Screen  // the week's plan, to buy, deals and coupons, savings (web/groceries.html)
    data object MyDay : Screen      // your personal assistant: today, week, month, trips, email that needs you (web/myday.html)
    data object Intelligence : Screen
    data object Maestro : Screen
    data object Trips : Screen      // Trips & Deals: travel and deals as tabs (Nav.kt)
    data object Discover : Screen   // News, Intelligence, Library and Reports as tabs (Nav.kt)
    data object More : Screen       // how Buddy runs and your setup (Nav.kt)
    data object Explore : Screen    // the redesign: News, Deals, Travel, Research (Nav.kt)
    data object Profile : Screen    // the redesign: account, AI and privacy, connections, security (Nav.kt)
    data object Email : Screen      // the kinds of email you get and what Buddy does with each (web/mail.html)
    data object Travel : Screen
    data object Connections : Screen
    data class LibraryItem(val id: String) : Screen
    data class Card(val json: String) : Screen
    data class Report(val id: Int) : Screen
}

@Suppress("DEPRECATION")
private fun Intent.parcelableExtraCompat(name: String): Uri? =
    if (Build.VERSION.SDK_INT >= 33) getParcelableExtra(name, Uri::class.java) else getParcelableExtra(name)

@Suppress("DEPRECATION")
private fun Intent.parcelableListExtraCompat(name: String): List<Uri> =
    (if (Build.VERSION.SDK_INT >= 33) getParcelableArrayListExtra(name, Uri::class.java)
    else getParcelableArrayListExtra<Uri>(name)).orEmpty()

class MainActivity : ComponentActivity() {
    companion object {
        const val EXTRA_JOB_ID = "app.buddy.JOB_ID"
        const val EXTRA_RIDE_APP = "app.buddy.RIDE_APP"  // a ride notification: open Uber / Lyft
        const val EXTRA_RIDE_URL = "app.buddy.RIDE_URL"
        const val EXTRA_RIDE_LABEL = "app.buddy.RIDE_LABEL"
        const val ACTION_LISTEN = "app.buddy.LISTEN"  // from the Quick Settings tile: start and listen
    }

    private lateinit var prefs: BuddyPrefs
    private val screen = mutableStateOf<Screen>(Screen.Talk)

    private val askPermissions =
        registerForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) { granted ->
            if (granted[Manifest.permission.RECORD_AUDIO] != false &&
                hasPermission(Manifest.permission.RECORD_AUDIO)
            ) {
                BuddyService.start(this)
            } else {
                BuddyState.add(Line("Buddy needs the microphone to hear you.", Speaker.ERROR))
            }
        }

    override fun onResume() {
        super.onResume()
        LocationShare.maybeSend(this)
        lifecycleScope.launch { HealthSync.maybeSync(this@MainActivity, prefs.link) }  // the Health group, every 6 h
        lifecycleScope.launch { ContactsSync.maybeSync(this@MainActivity, prefs.link) }  // who's calling, every 6 h
        BuddyService.instance?.claimEarbud() // opening Buddy takes the earbud button back from music apps
        Links.buddyInFront = true
        Links.resumed(this)
        Diag.event("background", "app_foreground")
    }

    override fun onPause() {
        super.onPause()
        Links.buddyInFront = false
        Diag.event("background", "app_background")
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        // Photos and map tiles in cards; OpenStreetMap asks apps to say who they are.
        coil.Coil.setImageLoader(
            coil.ImageLoader.Builder(this)
                .okHttpClient {
                    okhttp3.OkHttpClient.Builder().addInterceptor { chain ->
                        chain.proceed(chain.request().newBuilder()
                            .header("User-Agent", "Buddy/1.0 (personal assistant app)").build())
                    }.build()
                }
                .crossfade(true)
                .build()
        )
        prefs = BuddyPrefs(this)
        Theme.choice = prefs.theme
        NavLayout.v2 = prefs.navV2
        Theme.light = Theme.isLight(Theme.choice, phoneDark = (resources.configuration.uiMode and
            android.content.res.Configuration.UI_MODE_NIGHT_MASK) == android.content.res.Configuration.UI_MODE_NIGHT_YES)
        if (prefs.link == null) screen.value = Screen.Settings
        openJobFrom(intent)
        openRideFrom(intent)
        uploadSharedFrom(intent)
        setContent {
            val phoneDark = androidx.compose.foundation.isSystemInDarkTheme()
            LaunchedEffect(phoneDark, Theme.choice) { Theme.light = Theme.isLight(Theme.choice, phoneDark) }
            val light = Theme.light
            androidx.compose.runtime.LaunchedEffect(light) {  // dark status-bar icons on the light look
                androidx.core.view.WindowCompat.getInsetsController(window, window.decorView).apply {
                    isAppearanceLightStatusBars = light
                    isAppearanceLightNavigationBars = light
                }
            }
            val scheme = buddyColorScheme()  // Material's parts in the same tokens as Pal (Theme.kt)
            MaterialTheme(colorScheme = scheme) {
                BuddyScreen(
                    prefs = prefs,
                    screen = screen.value,
                    onNavigate = { screen.value = it },
                    onSaveLink = { link ->
                        prefs.link = link
                        BuddyService.instance?.reconnect() ?: startBuddy()
                    },
                    onStart = ::startBuddy,
                    onBattery = ::askBatteryExemption,
                    batteryOk = ::batteryOk,
                )
            }
        }
        if (prefs.link != null) startBuddy()
        listenFrom(intent)
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        openJobFrom(intent)
        openRideFrom(intent)
        uploadSharedFrom(intent)
        listenFrom(intent)
    }

    /** Share -> Buddy from Files, Photos, Gmail...: the files go to Buddy's library. */
    private fun uploadSharedFrom(intent: Intent?) {
        val uris: List<Uri> = when (intent?.action) {
            Intent.ACTION_SEND -> listOfNotNull(intent.parcelableExtraCompat(Intent.EXTRA_STREAM))
            Intent.ACTION_SEND_MULTIPLE -> intent.parcelableListExtraCompat(Intent.EXTRA_STREAM)
            else -> return
        }
        val note = intent.getStringExtra(Intent.EXTRA_TEXT).orEmpty()
        intent.action = null  // once: not again on rotation
        if (uris.isEmpty()) {
            if (note.isNotBlank()) BuddyService.instance?.sayToBuddy("Remember this: $note")
            return
        }
        LibraryUpload.upload(this, uris, note)
    }

    /** A tapped ride notification: Buddy is on screen now, so Uber or Lyft may open. */
    private fun openRideFrom(intent: Intent?) {
        val url = intent?.getStringExtra(EXTRA_RIDE_URL) ?: return
        intent.removeExtra(EXTRA_RIDE_URL)
        Links.launch(this, RideLink(intent.getStringExtra(EXTRA_RIDE_APP) ?: "", url,
            intent.getStringExtra(EXTRA_RIDE_LABEL) ?: ""))
    }

    /** The Quick Settings tile: Buddy is on screen now, so the microphone may start. */
    private fun listenFrom(intent: Intent?) {
        if (intent?.action != ACTION_LISTEN || prefs.link == null || !hasPermission(Manifest.permission.RECORD_AUDIO)) return
        if (BuddyState.ui.value.listening) return
        startForegroundService(Intent(this, BuddyService::class.java).setAction(BuddyService.ACTION_TOGGLE))
    }

    private fun openJobFrom(intent: Intent?) {
        val id = intent?.getIntExtra(EXTRA_JOB_ID, -1) ?: -1
        if (id > 0) screen.value = Screen.Report(id)
    }

    private fun startBuddy() {
        val needed = buildList {
            add(Manifest.permission.RECORD_AUDIO)
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) add(Manifest.permission.POST_NOTIFICATIONS)
        }.filterNot(::hasPermission)
        if (needed.isEmpty()) BuddyService.start(this) else askPermissions.launch(needed.toTypedArray())
    }

    private fun hasPermission(permission: String) =
        checkSelfPermission(permission) == PackageManager.PERMISSION_GRANTED

    private fun batteryOk(): Boolean =
        getSystemService(PowerManager::class.java).isIgnoringBatteryOptimizations(packageName)

    /** Samsung puts background apps to sleep; this asks to keep Buddy awake. */
    @SuppressLint("BatteryLife")
    private fun askBatteryExemption() {
        startActivity(
            Intent(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS, Uri.parse("package:$packageName"))
        )
    }
}

@Composable
private fun BuddyScreen(
    prefs: BuddyPrefs,
    screen: Screen,
    onNavigate: (Screen) -> Unit,
    onSaveLink: (ServerLink) -> Unit,
    onStart: () -> Unit,
    onBattery: () -> Unit,
    batteryOk: () -> Boolean,
) {
    val ui by BuddyState.ui.collectAsState()
    // The phone's Back goes up one level, then to the conversation; from the conversation it leaves the app.
    BackHandler(enabled = screen != Screen.Talk) { onNavigate(parentOf(screen) ?: Screen.Talk) }
    // The Today strip and the bell's count (Today.kt): read again whenever the screen changes. Opening Alerts
    // tells the server they were seen, so the count starts again from there.
    var today by remember { mutableStateOf(TodayState()) }
    var folio by remember { mutableStateOf<PortfolioCard?>(null) }  // the paper portfolio card (Portfolio.kt)
    // The phone's update levels for the Security page, once each time the app starts (PhoneCheck.kt).
    LaunchedEffect(prefs.link) { prefs.link?.let { PhoneCheck.send(it) } }
    LaunchedEffect(screen, prefs.link) {
        val link = prefs.link ?: return@LaunchedEffect
        if (screen == Screen.Alerts) {
            TodayApi.seen(link)
            today = today.copy(newAlerts = 0)
        } else {
            today = TodayApi.load(link)
            folio = PortfolioApi.load(link)
        }
    }

    // One header, the screen, then the bar with the five places (Nav.kt). The conversation lives on the Buddy
    // place only; on every other screen a microphone button talks to the same conversation.
    // On a wide screen (the Fold opened, a tablet) the five places move to a rail on the left side.
    // Scan food from any screen: what it read opens Health, which notes it by time and place (scanmeal.py).
    val scanFood = rememberFoodScanner { read -> Jump.health = read; onNavigate(Screen.Health) }
    BoxWithConstraints(Modifier.fillMaxSize().background(Ink).safeDrawingPadding()) {
    val wide = maxWidth >= 600.dp
    val sidePanel = maxWidth >= 840.dp  // the open Fold: Home's panel beside the conversation
    Row(Modifier.fillMaxSize()) {
    if (wide) SideRail(placeOf(screen)) { onNavigate(homeOf(it)) }
    Column(Modifier.weight(1f).fillMaxHeight()) {
        Row(Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 10.dp),
            verticalAlignment = Alignment.CenterVertically) {
            val parent = parentOf(screen)
            if (parent != null) {
                RoundIconButton(Glyph.BACK, "Back") { onNavigate(parent) }
                Spacer(Modifier.size(10.dp))
            }
            if (screen == Screen.Talk) {  // the conversation carries the wordmark (buddy-redesign/01-brand)
                Icon(painterResource(R.drawable.buddy_wordmark), contentDescription = "Buddy", tint = Pal.text,
                    modifier = Modifier.size(width = 72.dp, height = 30.dp))
            } else {
                Text(titleOf(screen), color = Pal.text, fontSize = 22.sp, fontWeight = FontWeight.SemiBold)
            }
            Spacer(Modifier.size(10.dp))
            Box(Modifier.size(8.dp).background(if (ui.online) Listening else Muted, CircleShape))
            Spacer(Modifier.size(6.dp))
            Text(if (screen == Screen.Talk) ui.connection else "", color = Muted, fontSize = 13.sp, maxLines = 1,
                modifier = Modifier.weight(1f))
            if (screen != Screen.Alerts) BellButton(today.newAlerts) { onNavigate(Screen.Alerts) }
        }
        Box(Modifier.weight(1f).fillMaxWidth()) {
          Column(Modifier.fillMaxSize().padding(horizontal = 16.dp)) {

        when (screen) {
            Screen.Settings -> {
                SettingsPanel(prefs, onSaveLink, onBattery, batteryOk, onDone = { onNavigate(settingsParent()) })
                return@Column
            }
            Screen.Reports -> {
                ReportsScreen(prefs.link) { onNavigate(Screen.Report(it)) }
                return@Column
            }
            Screen.Insights -> {  // every model request: now the Usage tab of Buddy Maestro (Maestro.kt)
                MaestroScreen(prefs.link, openUsage = true)
                return@Column
            }
            Screen.Connections -> {  // Buddy Connect: every outside service, its state, a Test button (Connections.kt)
                ConnectionsScreen(prefs.link)
                return@Column
            }
            Screen.Travel -> {
                TravelScreen(prefs.link)
                return@Column
            }
            Screen.Dashboard -> {  // Money, the money dashboard and card benefits, as tabs (Dashboard.kt)
                DashboardScreen(prefs.link) { onNavigate(Screen.Reports) }
                return@Column
            }
            Screen.Library -> {
                LibraryScreen(prefs.link) { onNavigate(Screen.LibraryItem(it)) }
                return@Column
            }
            is Screen.LibraryItem -> {
                LibraryItemScreen(prefs.link, screen.id) { onNavigate(Screen.Library) }
                return@Column
            }
            is Screen.Card -> {
                CardScreen(screen.json)
                return@Column
            }
            is Screen.Report -> {  // every report in the dashboards' look (web/report.html)
                BuddyPage(prefs.link, "report.html", "id=${screen.id}")
                return@Column
            }
            Screen.Investments -> {  // trade strategy, market trends, Plaid accounts, watchlist (web/invest.html)
                val part = remember { Jump.invest.also { Jump.invest = null } }  // read once: a Home chip or card
                BuddyPage(prefs.link, "invest.html", if (part != null) "part=$part" else "")
                return@Column
            }
            Screen.Deals -> {  // deals from the feeds and the deals inbox, with price history (web/deals.html)
                BuddyPage(prefs.link, "deals.html")
                return@Column
            }
            Screen.Alerts -> {  // what Buddy sent on its own, by category, with thumbs and levels (web/alerts.html)
                BuddyPage(prefs.link, "alerts.html")
                return@Column
            }
            Screen.Maestro -> {  // Buddy Maestro: AI providers, who may see what, which does each job (web/maestro.html)
                MaestroScreen(prefs.link)
                return@Column
            }
            Screen.Intelligence -> {  // the Buddy Intelligence Platform: convergence, stages, evidence (web/intel.html)
                BuddyPage(prefs.link, "intel.html")
                return@Column
            }
            Screen.Health -> {  // the owner's health numbers by rules; no AI model is given them (web/health.html)
                HealthScreen(prefs.link)  // with "Scan food": a pack's barcode read on the phone (FoodScan.kt)
                return@Column
            }
            Screen.Groceries -> {  // advice per item, the week's plan, grocery deals, coupons to clip, savings
                GroceriesScreen(prefs.link)
                return@Column
            }
            Screen.Security -> {  // the daily threat watch: layers, open and fixed findings (web/security.html)
                BuddyPage(prefs.link, "security.html")
                return@Column
            }
            Screen.News -> {  // topics you picked, and what's trending on them (web/news.html)
                BuddyPage(prefs.link, "news.html")
                return@Column
            }
            Screen.Trips -> {
                TripsScreen(prefs.link)
                return@Column
            }
            Screen.Discover -> {
                DiscoverScreen(prefs.link, onNavigate)
                return@Column
            }
            Screen.More -> {
                MoreScreen(onNavigate)
                return@Column
            }
            Screen.Explore -> {
                ExploreScreen(prefs.link, onNavigate)
                return@Column
            }
            Screen.Profile -> {
                ProfileScreen(onNavigate)
                return@Column
            }
            Screen.Email -> {
                BuddyPage(prefs.link, "mail.html")
                return@Column
            }
            Screen.MyDay -> {  // the personal assistant's day, week, month, trips and email that needs you
                BuddyPage(prefs.link, "myday.html")
                return@Column
            }
            Screen.Talk -> Unit
        }

        if (!ui.running) {
            Button(onClick = onStart, modifier = Modifier.fillMaxWidth()) { Text("Start Buddy") }
        }

        val quick: (Quick) -> Unit = { openQuick(it, onNavigate) }
        if (NavLayout.v2 && sidePanel) {
            // The open Fold: the conversation and composer on the left; quick actions, anything waiting for a
            // yes, and today's reminders and bills on the right (Home.kt).
            Row(Modifier.weight(1f).fillMaxWidth()) {
                Column(Modifier.weight(1f).fillMaxHeight()) {
                    Transcript(ui.lines, Modifier.weight(1f), { onNavigate(Screen.Insights) },
                        { onNavigate(Screen.Card(it)) }) { onNavigate(Screen.Report(it)) }
                    Controls(ui, prefs, scanFood)
                }
                Spacer(Modifier.width(16.dp))
                Column(Modifier.width(340.dp).fillMaxHeight().verticalScroll(rememberScrollState())
                    .padding(bottom = 16.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
                    QuickActions(grid = true, onPick = quick)
                    folio?.let { PortfolioTile(it) { quick(Quick.PORTFOLIO) } }
                    ui.approval?.let { question -> ApprovalCard(question) }
                    TodayStrip(today, { onNavigate(Screen.Dashboard) }) { Jump.groceries = "list"; onNavigate(Screen.Groceries) }
                }
            }
        } else {
            if (NavLayout.v2) QuickActions(grid = false, onPick = quick)  // Home: one tap to the six things done most
            if (NavLayout.v2) folio?.let { PortfolioTile(it, slim = true) { quick(Quick.PORTFOLIO) } }
            TodayStrip(today, { onNavigate(Screen.Dashboard) }) { Jump.groceries = "list"; onNavigate(Screen.Groceries) }
            Transcript(ui.lines, Modifier.weight(1f), { onNavigate(Screen.Insights) }, { onNavigate(Screen.Card(it)) }) {
                onNavigate(Screen.Report(it))
            }
            ui.approval?.let { question -> ApprovalCard(question) }
            Controls(ui, prefs, scanFood)
        }
          }
          // Health keeps its own Log BP and Scan food buttons instead: health isn't spoken into the conversation.
          if (screen != Screen.Talk && screen != Screen.Settings && !(NavLayout.v2 && screen == Screen.Health)) {
              TalkAnywhere(ui, Modifier.align(Alignment.BottomEnd).padding(16.dp),
                  onScan = if (screen != Screen.Health) scanFood else null)
          }
        }
        if (!wide) BottomBar(placeOf(screen)) { onNavigate(homeOf(it)) }
    }
    }
    }
}

/** Buddy asked for a yes: one tap answers, like saying "yes" or "no". */
@Composable
private fun ApprovalCard(question: String) {
    Column(
        Modifier.fillMaxWidth().padding(top = 8.dp)
            .background(Panel, RoundedCornerShape(14.dp)).padding(12.dp),
    ) {
        Text(question, color = Pal.text, fontSize = 15.sp)
        Row(Modifier.fillMaxWidth().padding(top = 8.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            Button(onClick = { BuddyService.instance?.answerApproval(true) }, modifier = Modifier.weight(1f)) {
                Text("Approve")
            }
            OutlinedButton(onClick = { BuddyService.instance?.answerApproval(false) }, modifier = Modifier.weight(1f)) {
                Text("Decline")
            }
        }
    }
}

@Composable
private fun Transcript(
    lines: List<Line>,
    modifier: Modifier,
    onOpenInsights: () -> Unit,
    onOpenCard: (String) -> Unit,
    onOpenReport: (Int) -> Unit,
) {
    val state = rememberLazyListState()
    LaunchedEffect(lines.size, lines.lastOrNull()?.text) {
        if (lines.isNotEmpty()) state.animateScrollToItem(lines.lastIndex)
    }
    if (lines.isEmpty()) {
        Box(modifier.fillMaxWidth(), contentAlignment = Alignment.Center) {
            Text("Tap the mic and talk, or type below.\nTry: \"what's on today?\"", color = Muted,
                fontSize = 15.sp, textAlign = TextAlign.Center)
        }
        return
    }
    LazyColumn(modifier.fillMaxWidth(), state = state, verticalArrangement = Arrangement.spacedBy(10.dp),
        contentPadding = PaddingValues(vertical = 8.dp)) {
        itemsIndexed(lines) { i, line ->
            val previous = lines.getOrNull(i - 1)
            // A small time label when the conversation picks up again after a pause.
            if (previous == null || line.at - previous.at > 10 * 60_000) TimeLabel(line.at)
            when (line.from) {
                Speaker.YOU -> UserBubble(line)
                Speaker.STATUS -> StatusLine(line.text)
                Speaker.ERROR -> SystemNote(line.text)
                else -> BuddyBubble(line, onOpenInsights, onOpenReport, onOpenCard)
            }
        }
    }
}

private val TIME = java.text.SimpleDateFormat("EEE HH:mm", java.util.Locale.getDefault())

@Composable
private fun TimeLabel(at: Long) {
    Text(TIME.format(java.util.Date(at)), color = Muted, fontSize = 12.sp, textAlign = TextAlign.Center,
        modifier = Modifier.fillMaxWidth().padding(top = 4.dp))
}

@Composable
private fun UserBubble(line: Line) {
    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.End) {
        Text(line.text, color = Pal.text, fontSize = 16.sp,
            modifier = Modifier.widthIn(max = 520.dp)
                .background(Accent.copy(alpha = 0.45f), RoundedCornerShape(18.dp, 18.dp, 4.dp, 18.dp))
                .padding(horizontal = 14.dp, vertical = 10.dp))
    }
}

@Composable
private fun StatusLine(text: String) {
    Row(Modifier.padding(start = 4.dp), verticalAlignment = Alignment.CenterVertically) {
        Box(Modifier.size(8.dp).background(Thinking, CircleShape))
        Spacer(Modifier.width(8.dp))
        Text(text, color = Muted, fontSize = 13.sp, fontStyle = FontStyle.Italic)
    }
}

@Composable
private fun SystemNote(text: String) {
    Text("ⓘ  $text", color = Pal.info, fontSize = 12.sp, textAlign = TextAlign.Center,
        modifier = Modifier.fillMaxWidth().padding(horizontal = 24.dp))
}

private fun nudgeLabel(line: Line): String = when {
    line.from == Speaker.WHISPER -> "🤫 Whisper"
    line.opensInsights -> "🩺 Daily check · tap for Insights"
    line.jobId != null && line.kind == "job_done" && line.text.startsWith("Done:") -> "\u2705 Task done \u00B7 tap for the report"
    line.jobId != null -> "📄 Report ready · tap to open"
    line.category.isNotEmpty() && line.category != "Other" -> when (line.category) {
        "Investing" -> "💹 Investing"; "Deals" -> "🏷️ Deals"; "Travel" -> "✈️ Travel"; "Email" -> "✉️ Email"
        "Reminders" -> "⏰ Reminder"; "Health" -> "🩺 Health"; "Money" -> "💳 Money"; "Tasks" -> "✅ Tasks"
        "Messages" -> "🔔 Messages"; "Briefing" -> "☀️ Briefing"; "Home" -> "🏠 Home"; "Learning" -> "🎓 Learning"
        else -> "💬 ${line.category}"
    }
    line.kind.contains("remind") -> "⏰ Reminder"
    line.kind.contains("brief") || line.kind.contains("morning") -> "☀️ Briefing"
    line.kind.contains("mail") -> "✉️ Email"
    line.kind.contains("price") || line.kind.contains("deal") -> "🏷️ Price watch"
    line.kind.contains("notification") -> "🔔 Notification"
    else -> "💬 Buddy"
}

@Composable
private fun BuddyBubble(line: Line, onOpenInsights: () -> Unit, onOpenReport: (Int) -> Unit, onOpenCard: (String) -> Unit) {
    val special = line.from == Speaker.NUDGE || line.from == Speaker.WHISPER
    Column(Modifier.fillMaxWidth()) {
        if (line.text.isNotEmpty()) {
            Row(verticalAlignment = Alignment.Top) {
                Box(Modifier.padding(top = 2.dp).size(28.dp).background(
                    if (special) Talking.copy(alpha = 0.3f) else Accent.copy(alpha = 0.25f), CircleShape),
                    contentAlignment = Alignment.Center) { Text("B", color = Pal.text, fontSize = 13.sp, fontWeight = FontWeight.Bold) }
                Spacer(Modifier.width(8.dp))
                Column(
                    Modifier.widthIn(max = 560.dp)
                        .background(Panel, RoundedCornerShape(4.dp, 18.dp, 18.dp, 18.dp))
                        .then(if (line.jobId != null) Modifier.clickable { onOpenReport(line.jobId) } else Modifier)
                        .then(if (line.opensInsights) Modifier.clickable { onOpenInsights() } else Modifier)
                        .padding(horizontal = 14.dp, vertical = 10.dp)
                ) {
                    if (special) Text(nudgeLabel(line), color = Talking, fontSize = 12.sp, fontWeight = FontWeight.SemiBold,
                        modifier = Modifier.padding(bottom = 4.dp))
                    RichText(line.text, italic = line.from == Speaker.WHISPER)
                }
            }
        }
        line.cards?.let { Box(Modifier.padding(start = 36.dp)) { CardsRow(it, onOpenCard) } }
        if (line.text.isNotEmpty() && (line.from == Speaker.BUDDY || line.from == Speaker.NUDGE)) {
            val turn = line.turn
            val nudgeId = line.nudgeId
            if (line.how.isNotBlank())  // how this was answered: which AI, and the tools it used
                Text(line.how, fontSize = 12.sp, color = Muted, modifier = Modifier.padding(start = 36.dp, top = 2.dp))
            Row(Modifier.padding(start = 30.dp), verticalAlignment = Alignment.CenterVertically) {
                if (line.from == Speaker.BUDDY && turn != null)
                    Thumbs(line.rating) { BuddyService.instance?.rate(turn, it) }
                else if (line.from == Speaker.NUDGE && nudgeId != null)  // Buddy learns which kinds of message matter
                    Thumbs(line.rating) { BuddyService.instance?.rateNudge(nudgeId, it) }
                CopyButton(line.text)
                if (line.text.length > 200)  // a lesson or a long alert: hear it instead of reading it
                    Text("Listen", fontSize = 12.sp, color = Muted,
                        modifier = Modifier.clickable { BuddyService.instance?.readAloud(line.text) }
                            .padding(horizontal = 8.dp, vertical = 4.dp))
            }
        }
    }
}

private val URL = Regex("""https://[^\s)]+""")
private val BOLD = Regex("""\*\*(.+?)\*\*""")

/** Enough formatting for a chat: **bold**, bullet and numbered lists, tappable links. */
@Composable
private fun RichText(text: String, italic: Boolean = false) {
    val blocks = text.lines()
    Column(verticalArrangement = Arrangement.spacedBy(3.dp)) {
        blocks.forEach { raw ->
            val bullet = Regex("""^\s*(?:[-*•]|(\d+)[.)])\s+(.*)""").find(raw)
            val body = bullet?.groupValues?.get(2) ?: raw
            if (body.isBlank()) return@forEach
            val styled = buildAnnotatedString {
                var rest = body
                while (rest.isNotEmpty()) {
                    val b = BOLD.find(rest)
                    val u = URL.find(rest)
                    val next = listOfNotNull(b, u).minByOrNull { it.range.first }
                    if (next == null) { append(rest); break }
                    append(rest.substring(0, next.range.first))
                    if (next === b) {
                        withStyle(SpanStyle(fontWeight = FontWeight.SemiBold)) { append(next.groupValues[1]) }
                    } else {
                        withLink(LinkAnnotation.Url(next.value, TextLinkStyles(SpanStyle(color = Pal.link,
                            textDecoration = TextDecoration.Underline)))) {
                            append(next.value.removePrefix("https://").take(40))
                        }
                    }
                    rest = rest.substring(next.range.last + 1)
                }
            }
            Row {
                if (bullet != null) Text(if (bullet.groupValues[1].isNotEmpty()) "${bullet.groupValues[1]}. " else "•  ",
                    color = Muted, fontSize = 16.sp)
                Text(styled, color = Pal.text, fontSize = 16.sp, lineHeight = 22.sp,
                    fontStyle = if (italic) FontStyle.Italic else FontStyle.Normal)
            }
        }
    }
}

/** Copy a message's words (without the bold marks). */
@Composable
private fun CopyButton(text: String) {
    val clipboard = androidx.compose.ui.platform.LocalClipboardManager.current
    var copied by remember { mutableStateOf(false) }
    Text(
        if (copied) "Copied" else "Copy",
        fontSize = 12.sp,
        color = Muted,
        modifier = Modifier
            .clickable {
                clipboard.setText(androidx.compose.ui.text.AnnotatedString(text.replace("**", "")))
                copied = true
            }
            .padding(horizontal = 8.dp, vertical = 4.dp),
    )
}

/** Was this good? Tap again to take it back. */
@Composable
private fun Thumbs(rating: Int?, onRate: (Int?) -> Unit) {
    Row(Modifier.padding(start = 6.dp, top = 2.dp), horizontalArrangement = Arrangement.spacedBy(2.dp)) {
        listOf(1 to "👍", -1 to "👎").forEach { (value, icon) ->
            val on = rating == value
            Text(
                icon,
                fontSize = 13.sp,
                color = if (rating == null || on) Pal.text else Pal.text.copy(alpha = 0.3f),
                modifier = Modifier
                    .background(if (on) Accent.copy(alpha = 0.35f) else Color.Transparent, RoundedCornerShape(10.dp))
                    .clickable { onRate(if (on) null else value) }
                    .padding(horizontal = 6.dp, vertical = 2.dp)
                    .then(if (rating == null) Modifier.alpha(0.6f) else Modifier),
            )
        }
    }
}

/** The bottom bar: mode and hands-free on one slim line, then typing and the mic. */
@Composable
private fun Controls(ui: UiState, prefs: BuddyPrefs, onScan: () -> Unit) {
    val service = BuddyService.instance
    var handsFree by remember { mutableStateOf(prefs.handsFree) }
    var roomLanguage by remember { mutableStateOf(prefs.roomLanguage) }
    var languageMenu by remember { mutableStateOf(false) }
    var typed by remember { mutableStateOf("") }
    val context = LocalContext.current
    // The paperclip: documents, photos, PDFs, spreadsheets, CSV, JSON into Buddy's library (the typed text is the note).
    val pickFiles = rememberLauncherForActivityResult(ActivityResultContracts.OpenMultipleDocuments()) { uris ->
        if (uris.isNotEmpty()) {
            LibraryUpload.upload(context, uris, typed.trim())
            typed = ""
        }
    }

    val stateColor by animateColorAsState(
        when {
            ui.speaking -> Talking
            ui.thinking -> Thinking
            ui.listening -> Listening
            else -> Accent
        },
        label = "mic",
    )
    val status = when {
        ui.onCall -> "Paused while you're on a call"
        ui.speaking -> "Talking. Speak to interrupt."
        ui.thinking -> "Got it, thinking…"
        ui.listening && ui.mode == Mode.LISTEN_IN && ui.conversationOpen -> "Listening to you, just reply"
        ui.listening && ui.mode == Mode.LISTEN_IN -> "Listening to the room. Say \"Hey Buddy…\""
        ui.listening -> "Listening…"
        ui.mode == Mode.LISTEN_IN -> "Tap the mic to listen to the room"
        else -> "Tap the mic or your earbud to talk"
    }

    Column(Modifier.fillMaxWidth().padding(top = 6.dp, bottom = 10.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
            // Talk | Listen-in, as one small switch.
            Row(Modifier.background(Panel, RoundedCornerShape(50)).padding(3.dp)) {
                listOf(Mode.TALK to "Talk", Mode.LISTEN_IN to "Listen-in").forEach { (mode, label) ->
                    val on = ui.mode == mode
                    Text(label, color = if (on) Pal.onChip else Pal.text, fontSize = 13.sp,
                        fontWeight = if (on) FontWeight.SemiBold else FontWeight.Normal,
                        modifier = Modifier.clip(RoundedCornerShape(50))
                            .background(if (on) Pal.chipSoft else Color.Transparent)
                            .clickable { switchMode(mode, ui) }
                            .padding(horizontal = 12.dp, vertical = 6.dp))
                }
            }
            Text(status, color = Muted, fontSize = 13.sp, maxLines = 1, overflow = TextOverflow.Ellipsis,
                modifier = Modifier.weight(1f).padding(horizontal = 10.dp))
            if (ui.mode == Mode.TALK) {
                Text(if (handsFree) "🎧 Hands-free" else "🎧 Tap-to-talk",
                    color = if (handsFree) Listening else Muted, fontSize = 13.sp,
                    modifier = Modifier.clip(RoundedCornerShape(50))
                        .background(if (handsFree) Listening.copy(alpha = 0.15f) else Panel)
                        .clickable { handsFree = !handsFree; prefs.handsFree = handsFree }
                        .padding(horizontal = 10.dp, vertical = 6.dp))
            } else {
                Box {
                    Text("🌐 " + (ROOM_LANGUAGES.firstOrNull { it.first == roomLanguage }?.second ?: roomLanguage),
                        color = Pal.text, fontSize = 13.sp,
                        modifier = Modifier.clip(RoundedCornerShape(50)).background(Panel)
                            .clickable { languageMenu = true }.padding(horizontal = 10.dp, vertical = 6.dp))
                    DropdownMenu(expanded = languageMenu, onDismissRequest = { languageMenu = false }) {
                        ROOM_LANGUAGES.forEach { (code, name) ->
                            DropdownMenuItem(text = { Text(name) }, onClick = {
                                roomLanguage = code
                                prefs.roomLanguage = code
                                languageMenu = false
                                if (ui.listening && ui.mode == Mode.LISTEN_IN) service?.startListening(Mode.LISTEN_IN)
                            })
                        }
                    }
                }
            }
        }

        // Typing, and one round button: Send when there's text, the mic otherwise.
        Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
            Box(
                Modifier.size(44.dp).clip(CircleShape).background(Panel).clickable { pickFiles.launch(arrayOf("*/*")) },
                contentAlignment = Alignment.Center,
            ) { Text("📎", fontSize = 20.sp) }
            Spacer(Modifier.width(8.dp))
            Box(  // Scan food: a pack's barcode or a dish, noted in the meal for the time (Health)
                Modifier.size(44.dp).clip(CircleShape).background(Panel).clickable(onClick = onScan)
                    .semantics { contentDescription = "Scan food" },
                contentAlignment = Alignment.Center,
            ) { GlyphIcon(Glyph.SCAN, Pal.text, 20.dp) }
            Spacer(Modifier.width(8.dp))
            OutlinedTextField(
                value = typed,
                onValueChange = { typed = it },
                placeholder = { Text("Message Buddy") },
                maxLines = 4,
                shape = RoundedCornerShape(24.dp),
                modifier = Modifier.weight(1f),
            )
            Spacer(Modifier.width(10.dp))
            val sending = typed.isNotBlank()
            val pulse = rememberInfiniteTransition(label = "pulse")
            val scale by pulse.animateFloat(1f, if (ui.listening && !sending) 1.12f else 1f,
                infiniteRepeatable(tween(900), RepeatMode.Reverse), label = "scale")
            Box(
                Modifier.size(56.dp).scale(scale).background(if (sending) Accent else stateColor, CircleShape)
                    .clickable(enabled = service != null) {
                        if (sending) { service?.sayToBuddy(typed.trim()); typed = "" } else service?.toggle()
                    },
                contentAlignment = Alignment.Center,
            ) {
                Text(if (sending) "➤" else if (ui.listening) "■" else "🎙️",
                    color = Pal.onChip, fontSize = if (sending) 22.sp else 20.sp)
            }
        }
    }
}

private fun switchMode(mode: Mode, ui: UiState) {
    val service = BuddyService.instance
    if (ui.listening && service != null) service.startListening(mode)
    else BuddyState.update { it.copy(mode = mode) }
}

@Composable
private fun SettingsPanel(
    prefs: BuddyPrefs,
    onSaveLink: (ServerLink) -> Unit,
    onBattery: () -> Unit,
    batteryOk: () -> Boolean,
    onDone: () -> Unit,
) {
    val saved = prefs.link
    var linkText by remember { mutableStateOf(saved?.baseUrl ?: "") }
    var tokenText by remember { mutableStateOf("") }
    var problem by remember { mutableStateOf<String?>(null) }
    var earbudMic by remember { mutableStateOf(prefs.earbudMic) }
    var listenMic by remember { mutableStateOf(prefs.listenMic) }
    var earbudsStart by remember { mutableStateOf(prefs.earbudsStart) }
    var speechEngine by remember { mutableStateOf(prefs.speechEngine) }
    var deviceName by remember { mutableStateOf(prefs.deviceName) }
    var shareCalendar by remember { mutableStateOf(prefs.shareCalendar) }
    var shareLocation by remember { mutableStateOf(prefs.shareLocation) }
    var workBusyOnly by remember { mutableStateOf(prefs.workBusyOnly) }
    val context = LocalContext.current
    var shareContacts by remember { mutableStateOf(ContactsSync.enabled(context) && ContactsSync.allowed(context)) }
    var contactsNote by remember { mutableStateOf("") }
    val settingsScope = rememberCoroutineScope()
    fun syncContactsNow() {
        val link = prefs.link ?: run { contactsNote = "Connect to your server first."; return }
        contactsNote = "Syncing…"
        settingsScope.launch {
            contactsNote = runCatching { "✓ Sent ${ContactsSync.sync(context, link)} contacts to your server" }
                .getOrElse { "✗ ${it.message}" }
        }
    }
    val askContacts = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { ok ->
        shareContacts = ok
        ContactsSync.setEnabled(context, ok)
        if (ok) syncContactsNow() else contactsNote = "Not allowed, so nothing was read."
    }
    val notificationsOn = NotificationManagerCompat.getEnabledListenerPackages(context).contains(context.packageName)
    val askLocation = rememberLauncherForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) { result ->
        val granted = result.values.any { it }
        shareLocation = granted
        prefs.shareLocation = granted
        if (granted) LocationShare.maybeSend(context, force = true)
    }
    // Reading lets Buddy see the calendar; writing lets it add an event after your yes (scheduling).
    val askCalendar = rememberLauncherForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) { got ->
        val granted = got[Manifest.permission.READ_CALENDAR] == true
        shareCalendar = granted
        prefs.shareCalendar = granted
        if (granted) BuddyService.instance?.syncCalendar()
    }

    var diagnosticsOn by remember { mutableStateOf(prefs.diagnostics) }
    Column(Modifier.verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(12.dp)) {
        SetupTestCard(prefs.link)
        Text("Look", color = Pal.text, fontSize = 18.sp)
        Text("Buddy follows the phone's light or dark setting unless you pick one here. Server pages follow too.",
            color = Muted, fontSize = 13.sp)
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            listOf(Theme.SYSTEM to "Follow the phone", Theme.LIGHT to "Light", Theme.DARK to "Dark")
                .forEach { (value, name) ->
                FilterChip(
                    selected = Theme.choice == value || (value == Theme.DARK && Theme.choice == Theme.DEFAULT),
                    onClick = { prefs.theme = value; Theme.choice = value },
                    label = { Text(name) },
                )
            }
        }
        Row(verticalAlignment = Alignment.CenterVertically) {
            Column(Modifier.weight(1f)) {
                Text("Collect diagnostics", color = Pal.text)
                Text("Mic levels, connection, background and timing events (never audio or words) for Insights → " +
                    "Experience health. Kept 30 days.", color = Muted, fontSize = 12.sp)
            }
            Switch(checked = diagnosticsOn, onCheckedChange = { diagnosticsOn = it; prefs.diagnostics = it })
        }
        Row(verticalAlignment = Alignment.CenterVertically) {
            Column(Modifier.weight(1f)) {
                Text("Layout: Home, Health, Money, Explore, Profile", color = Pal.text)
                Text("The redesign's five destinations. Off goes back to Buddy, Money, Trips & Deals, Discover, More.",
                    color = Muted, fontSize = 12.sp)
            }
            Switch(checked = NavLayout.v2, onCheckedChange = { NavLayout.v2 = it; prefs.navV2 = it })
        }
        Text("Your server", color = Pal.text, fontSize = 18.sp)
        Text(
            "Paste the link the server setup printed, like https://buddy.your-tailnet.ts.net/?token=… " +
                "Tailscale must be on for this phone to reach it.",
            color = Muted, fontSize = 14.sp,
        )
        OutlinedTextField(
            value = linkText,
            onValueChange = { linkText = it; problem = null },
            label = { Text("Server link") },
            singleLine = true,
            modifier = Modifier.fillMaxWidth(),
        )
        OutlinedTextField(
            value = tokenText,
            onValueChange = { tokenText = it; problem = null },
            label = { Text(if (saved != null) "Token (leave empty to keep the saved one)" else "Token, if not in the link") },
            singleLine = true,
            visualTransformation = PasswordVisualTransformation(),
            modifier = Modifier.fillMaxWidth(),
        )
        problem?.let { Text(it, color = Pal.bad, fontSize = 14.sp) }
        Button(onClick = {
            val link = ServerLink.parse(linkText, tokenText.trim().ifEmpty { saved?.token })
            if (link == null) {
                problem = "That doesn't look right. It must start with https:// and include the token."
            } else {
                onSaveLink(link)
                linkText = link.baseUrl
                tokenText = ""
                onDone()
            }
        }) { Text("Save and connect") }

        Spacer(Modifier.height(8.dp))
        Row(verticalAlignment = Alignment.CenterVertically) {
            Column(Modifier.weight(1f)) {
                Text("Use the earbud microphone", color = Pal.text)
                Text(
                    "For talking to Buddy in a pocket or a noisy place. Earbuds switch to headset mode, " +
                        "so Buddy's voice sounds more like a phone call.",
                    color = Muted, fontSize = 13.sp,
                )
            }
            Switch(checked = earbudMic, onCheckedChange = { earbudMic = it; prefs.earbudMic = it })
        }
        Text("Listen-in microphone", color = Pal.text)
        Text(
            "Automatic (best): the phone's mic, which hears the whole room, quiet voices boosted; the headset's " +
                "only while the phone is in your pocket (it switches after 3 s). Headset mics favour your own " +
                "voice and switch the earbuds to phone-call sound.",
            color = Muted, fontSize = 13.sp,
        )
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            listOf("auto" to "Automatic", "phone" to "Phone", "earbuds" to "Earbuds").forEach { (value, name) ->
                FilterChip(
                    selected = listenMic == value,
                    onClick = { listenMic = value; prefs.listenMic = value },
                    label = { Text(name) },
                )
            }
        }

        Spacer(Modifier.height(8.dp))
        Text("Speech recognition", color = Pal.text)
        Text(
            "Automatic: Whisper on your server whenever Buddy keeps listening (Talk, Listen-in, phone " +
                "closed): no beeps, good with Malayalam and English. The phone's recognizer for single " +
                "tap-to-talk questions. Phone: the phone's recognizer always (it beeps each time it restarts). " +
                "Server: Whisper always, most private. Whisper needs deploy/whisper.sh on the server.",
            color = Muted, fontSize = 13.sp,
        )
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            listOf("auto" to "Automatic", "phone" to "Phone", "server" to "Server").forEach { (value, name) ->
                FilterChip(
                    selected = speechEngine == value,
                    onClick = { speechEngine = value; prefs.speechEngine = value },
                    label = { Text(name) },
                )
            }
        }
        Spacer(Modifier.height(8.dp))
        Text("When earbuds connect", color = Pal.text)
        Text(
            "Listen-in: Buddy starts listening by itself; say \"Hey Buddy\" to talk to it, no tapping. " +
                "Talk: everything you say goes to Buddy, so only for when you're alone.",
            color = Muted, fontSize = 13.sp,
        )
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            listOf("listen" to "Listen-in", "talk" to "Talk", "off" to "Nothing").forEach { (value, name) ->
                FilterChip(
                    selected = earbudsStart == value,
                    onClick = { earbudsStart = value; prefs.earbudsStart = value },
                    label = { Text(name) },
                )
            }
        }

        Spacer(Modifier.height(8.dp))
        VoicePicker(prefs)
        SpeechTuning(prefs)
        VoiceMatch(prefs)

        Spacer(Modifier.height(8.dp))
        Text("This phone", color = Pal.text, fontSize = 18.sp)
        OutlinedTextField(
            value = deviceName,
            onValueChange = { deviceName = it; prefs.deviceName = it },
            label = { Text("Name, e.g. \"Fold 8\" or \"Work phone\"") },
            placeholder = { Text(android.os.Build.MODEL ?: "phone") },
            singleLine = true,
            modifier = Modifier.fillMaxWidth(),
        )
        Column {
            Text("Share notifications", color = Pal.text)
            Text(
                if (notificationsOn) "On. Buddy sees this phone's notifications (Teams, WhatsApp, bank alerts...). " +
                    "Codes and card numbers are masked; kept 7 days."
                else "Let Buddy see this phone's notifications, so it can tell you about Teams messages, " +
                    "meeting alerts and bank charges. You can switch it off any time.",
                color = Muted, fontSize = 13.sp,
            )
            OutlinedButton(
                onClick = { context.startActivity(Intent(Settings.ACTION_NOTIFICATION_LISTENER_SETTINGS)) },
                modifier = Modifier.padding(top = 4.dp),
            ) { Text(if (notificationsOn) "Change notification access" else "Turn on notification access") }
        }
        Column {
            val formsOn = FormHelper.enabled(context)
            Text("Fill forms in the browser", color = Pal.text)
            Text(
                if (formsOn) "On. Say \"help me fill this form\" with a form open in Chrome: Buddy reads it, tells you " +
                    "its answers and fills them after you say yes. It never touches passwords or presses Submit."
                else "Let Buddy read and fill forms in Chrome or Samsung Internet when you ask. Turn on " +
                    "\"Buddy form helper\" in Accessibility.",
                color = Muted, fontSize = 13.sp,
            )
            OutlinedButton(
                onClick = { context.startActivity(Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS)) },
                modifier = Modifier.padding(top = 4.dp),
            ) { Text(if (formsOn) "Change in Accessibility" else "Turn on in Accessibility") }
        }
        Column {
            val readerOn = RideReader.enabled(context)
            Text("Read Uber and Lyft prices", color = Pal.text)
            Text(
                if (readerOn) "On. When you say \"compare Uber and Lyft\", Buddy opens each app, reads the prices " +
                    "and tells you which is cheaper. It only sees those two apps, and never taps Confirm."
                else "Let Buddy read the prices Uber and Lyft show, so \"compare Uber and Lyft to the airport\" " +
                    "gets you both prices and the cheaper one. Turn on \"Buddy ride prices\" in Accessibility.",
                color = Muted, fontSize = 13.sp,
            )
            OutlinedButton(
                onClick = { context.startActivity(Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS)) },
                modifier = Modifier.padding(top = 4.dp),
            ) { Text(if (readerOn) "Change in Accessibility" else "Turn on in Accessibility") }
        }
        Row(verticalAlignment = Alignment.CenterVertically) {
            Column(Modifier.weight(1f)) {
                Text("Share my location", color = Pal.text)
                Text(
                    "So \"a spa near me\" works. Sent only to your server, only when you open or talk to Buddy, " +
                        "and only the latest one is kept. Choose \"approximate\" for neighbourhood-level only.",
                    color = Muted, fontSize = 13.sp,
                )
            }
            Switch(checked = shareLocation, onCheckedChange = { on ->
                if (on) askLocation.launch(arrayOf(Manifest.permission.ACCESS_FINE_LOCATION,
                                                   Manifest.permission.ACCESS_COARSE_LOCATION))
                else { shareLocation = false; prefs.shareLocation = false; LocationShare.stopSharing() }
            })
        }
        Row(verticalAlignment = Alignment.CenterVertically) {
            Column(Modifier.weight(1f)) {
                Text("Share calendar", color = Pal.text)
                Text(
                    "This phone's calendars, including a work calendar that Outlook or Teams syncs here.",
                    color = Muted, fontSize = 13.sp,
                )
            }
            Switch(checked = shareCalendar, onCheckedChange = { on ->
                if (on) askCalendar.launch(arrayOf(Manifest.permission.READ_CALENDAR, Manifest.permission.WRITE_CALENDAR))
                else { shareCalendar = false; prefs.shareCalendar = false }
            })
        }
        Row(verticalAlignment = Alignment.CenterVertically) {
            Column(Modifier.weight(1f)) {
                Text("Share contacts", color = Pal.text)
                Text(
                    "Names and phone numbers only, so Buddy knows who's calling and \"reply to Priya\" finds her " +
                        "chat. Sent only to your server, every 6 hours. Turning this off deletes them there.",
                    color = Muted, fontSize = 13.sp,
                )
                if (contactsNote.isNotEmpty()) Text(contactsNote, color = Muted, fontSize = 13.sp)
            }
            Switch(checked = shareContacts, onCheckedChange = { on ->
                if (on) {
                    if (ContactsSync.allowed(context)) {
                        shareContacts = true
                        ContactsSync.setEnabled(context, true)
                        syncContactsNow()
                    } else askContacts.launch(Manifest.permission.READ_CONTACTS)
                } else {
                    shareContacts = false
                    contactsNote = "Deleting…"
                    settingsScope.launch {
                        contactsNote = runCatching { "✓ Off. Deleted ${ContactsSync.forget(context, prefs.link)} numbers from your server" }
                            .getOrElse { "Off. Couldn't reach your server to delete them yet: ${it.message}" }
                    }
                }
            })
        }
        if (shareCalendar) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Column(Modifier.weight(1f)) {
                    Text("Work calendars: busy times only", color = Pal.text)
                    Text(
                        "Buddy sees \"Busy 10:00–11:00\" but no meeting titles or places from Exchange/Outlook " +
                            "calendars, so work details stay off your server.",
                        color = Muted, fontSize = 13.sp,
                    )
                }
                Switch(checked = workBusyOnly, onCheckedChange = {
                    workBusyOnly = it
                    prefs.workBusyOnly = it
                    BuddyService.instance?.syncCalendar()
                })
            }
        }

        if (!batteryOk()) {
            Column {
                Text("Keep Buddy awake", color = Pal.text)
                Text(
                    "Samsung phones put background apps to sleep, which would stop reminders and Listen-in.",
                    color = Muted, fontSize = 13.sp,
                )
                OutlinedButton(onClick = onBattery, modifier = Modifier.padding(top = 4.dp)) {
                    Text("Allow Buddy to run in the background")
                }
            }
        }
    }
}


/** Pick Buddy's voice: tap one to hear it. The list is this phone's English voices. */
private val TALK_LANGUAGES = listOf(
    "" to "The phone's language",
    "auto:ml-IN,en-IN" to "Malayalam + English (switches between them)",
    "ml-IN" to "Malayalam only",
    "auto:hi-IN,en-IN" to "Hindi + English",
    "auto:ta-IN,en-IN" to "Tamil + English",
    "auto" to "Any language (Buddy works it out)",
)

/** Voice speed, and how long a pause means you've finished (fast talkers: short). */
@Composable
private fun SpeechTuning(prefs: BuddyPrefs) {
    var rate by remember { mutableStateOf(prefs.voiceRate) }
    var pauses by remember { mutableStateOf(prefs.pauses) }
    var talkLanguage by remember { mutableStateOf(prefs.talkLanguage) }
    var muteBeep by remember { mutableStateOf(prefs.muteListenBeep) }
    var advanced by remember { mutableStateOf(!prefs.simpleRecognition) }
    Column(Modifier.fillMaxWidth().padding(top = 12.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically, modifier = Modifier.padding(bottom = 8.dp)) {
            Column(Modifier.weight(1f)) {
                Text("Silence the listening beep", color = Pal.text)
                Text("The phone's speech recognition beeps each time it starts listening again. While Buddy " +
                    "listens quietly, media and system sounds stay muted; they come back when Buddy talks or " +
                    "another app plays audio. The Server speech engine never beeps.", color = Muted, fontSize = 12.sp)
            }
            Switch(checked = muteBeep, onCheckedChange = { muteBeep = it; prefs.muteListenBeep = it })
        }
        Row(verticalAlignment = Alignment.CenterVertically, modifier = Modifier.padding(bottom = 8.dp)) {
            Column(Modifier.weight(1f)) {
                Text("Advanced phone recognition", color = Pal.text)
                Text("Lets the phone's recognizer switch between your languages and favour names Buddy knows. " +
                    "Some phones reject it and keep retrying (and beeping); Whisper on your server does both " +
                    "anyway.", color = Muted, fontSize = 12.sp)
            }
            Switch(checked = advanced, onCheckedChange = { advanced = it; prefs.simpleRecognition = !it })
        }
        Text("My languages (Talk mode)", color = Pal.text)
        Text("Buddy listens for these and replies in the one you use.", color = Muted, fontSize = 12.sp)
        Column(Modifier.padding(vertical = 4.dp)) {
            TALK_LANGUAGES.forEach { (value, label) ->
                Row(verticalAlignment = Alignment.CenterVertically,
                    modifier = Modifier.fillMaxWidth().clickable {
                        talkLanguage = value
                        prefs.talkLanguage = value
                        BuddyService.instance?.let { if (BuddyState.ui.value.listening) it.startListening(BuddyState.ui.value.mode) }
                    }.padding(vertical = 2.dp)) {
                    RadioButton(selected = talkLanguage == value, onClick = null)
                    Text(label, color = Pal.text, modifier = Modifier.padding(start = 8.dp))
                }
            }
        }
        Text("Buddy's voice speed: ${String.format(java.util.Locale.US, "%.1f", rate)}×", color = Pal.text)
        Slider(value = rate, onValueChange = { rate = it }, valueRange = 0.7f..1.4f, steps = 6,
            onValueChangeFinished = {
                prefs.voiceRate = rate
                BuddyService.instance?.previewVoice()
            })
        Text("Pauses when I talk", color = Pal.text, modifier = Modifier.padding(top = 8.dp))
        Text("Short if you talk fast and Buddy waits too long; long if it cuts you off mid-thought.",
            color = Muted, fontSize = 12.sp)
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp), modifier = Modifier.padding(top = 4.dp)) {
            listOf("short" to "Short", "normal" to "Normal", "long" to "Long").forEach { (value, label) ->
                FilterChip(selected = pauses == value, onClick = { pauses = value; prefs.pauses = value },
                    label = { Text(label) })
            }
        }
    }
}

@Composable
private fun VoiceMatch(prefs: BuddyPrefs) {
    val ui by BuddyState.ui.collectAsState()
    var closed by remember { mutableStateOf(prefs.closedListenIn) }
    var cleanUp by remember { mutableStateOf(prefs.noiseSuppress) }
    var askConsent by remember { mutableStateOf(false) }
    if (askConsent) VoiceConsent(ui.voicePolicyUrl, onAgree = {
        askConsent = false
        BuddyService.instance?.teachVoice(ui.voiceConsentVersion)
    }, onCancel = { askConsent = false })
    Column(Modifier.fillMaxWidth().padding(top = 16.dp)) {
        Text("Voice match (Talk mode)", color = Pal.text, fontSize = 18.sp)
        Text(
            when {
                !ui.voiceInstalled -> "Not installed on your server yet: run sudo bash /opt/buddy/deploy/update.sh."
                !ui.voiceEnrolled -> "Teach Buddy your voice and Talk mode answers only you: the TV and people " +
                    "around you are ignored. When it isn't sure it was you, it stays quiet."
                ui.voiceOn -> "On: Talk mode answers only your voice. Ignored you? Say \"Buddy, that was me\"."
                else -> "Off: Talk mode answers any voice."
            },
            color = Muted, fontSize = 13.sp,
        )
        ui.enrollResult?.let { Text(it, color = Pal.text, fontSize = 13.sp, modifier = Modifier.padding(top = 4.dp)) }
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically,
            modifier = Modifier.padding(top = 6.dp)) {
            Button(onClick = { askConsent = true },
                enabled = ui.voiceInstalled && ui.voiceSentences.isNotEmpty() && ui.enrollStep < 0) {
                Text(if (ui.voiceEnrolled) "Teach it again" else "Teach Buddy my voice")
            }
            if (ui.voiceEnrolled) {
                // Off deletes the voiceprint (the biometric policy promises it), so it's one button.
                TextButton(onClick = { BuddyService.instance?.setVoice(forget = true) }) {
                    Text("Turn off and forget my voice")
                }
            }
        }
        Row(verticalAlignment = Alignment.CenterVertically, modifier = Modifier.padding(top = 10.dp)) {
            Column(Modifier.weight(1f)) {
                Text("Phone closed → Listen-in", color = Pal.text)
                Text("With your headset on, folding the phone shut (or locking it) switches Talk to Listen-in; " +
                    "opening it switches back. Or say \"Talk mode\" / \"Listen-in mode\", or use the Buddy tile in " +
                    "Quick Settings.", color = Muted, fontSize = 12.sp)
            }
            Switch(checked = closed, onCheckedChange = { closed = it; prefs.closedListenIn = it })
        }
        Row(verticalAlignment = Alignment.CenterVertically, modifier = Modifier.padding(top = 10.dp)) {
            Column(Modifier.weight(1f)) {
                Text("Clean up background noise", color = Pal.text)
                Text("The phone's own noise suppressor (fans, traffic, hum) on audio your server hears. It keeps all " +
                    "voices, the TV's too. Insights → Hearing you compares on and off; takes effect next time the " +
                    "mic starts.", color = Muted, fontSize = 12.sp)
            }
            Switch(checked = cleanUp, onCheckedChange = { cleanUp = it; prefs.noiseSuppress = it })
        }
    }
    if (ui.enrollStep >= 0) {
        androidx.compose.material3.AlertDialog(
            onDismissRequest = {},
            confirmButton = {},
            title = { Text("Teach Buddy your voice") },
            text = {
                Column {
                    if (ui.enrollStep < ui.voiceSentences.size) {
                        Text("Sentence ${ui.enrollStep + 1} of ${ui.voiceSentences.size}: read it aloud in your " +
                            "normal voice", fontSize = 13.sp)
                        Text(ui.voiceSentences[ui.enrollStep], fontSize = 20.sp, fontWeight = FontWeight.SemiBold,
                            modifier = Modifier.padding(top = 10.dp))
                        Text("Listening for 5 seconds…", fontSize = 12.sp, modifier = Modifier.padding(top = 10.dp))
                    } else {
                        Text("Making your voiceprint…")
                    }
                }
            },
        )
    }
}

@Composable
private fun VoicePicker(prefs: BuddyPrefs) {
    var chosen by remember { mutableStateOf(prefs.voiceName) }
    var natural by remember { mutableStateOf(prefs.naturalVoice) }
    var open by remember { mutableStateOf(false) }
    val voices = remember(open) { BuddyService.instance?.voices().orEmpty() }
    Text("Buddy's voice", color = Pal.text, fontSize = 18.sp)
    Text(
        "Tap a voice to hear it. Voices come from the phone's speech engine; for more, open Android " +
            "Settings → Text-to-speech output → the engine's settings → Install voice data.",
        color = Muted, fontSize = 13.sp,
    )
    OutlinedButton(onClick = { open = !open }) { Text(if (open) "Hide voices" else "Choose a voice") }
    if (!open) return
    if (voices.isEmpty()) {
        Text("Start Buddy first, then come back here to pick a voice.", color = Muted, fontSize = 13.sp)
        return
    }
    Row(
        Modifier.fillMaxWidth().clickable {
            natural = true
            BuddyService.instance?.useNaturalVoice(true)
        }.padding(vertical = 6.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        RadioButton(selected = natural, onClick = null)
        Spacer(Modifier.width(8.dp))
        Column {
            Text("Natural voice", color = Pal.text, fontSize = 15.sp)
            Text(
                "The voice Buddy uses on phone calls. Each sentence goes from your Buddy server to ElevenLabs to " +
                    "be spoken. Anything about your health, and any sentence with an email, a phone number, an " +
                    "address or an account number, is said by the phone's voice instead. Needs internet; at most " +
                    "about a dollar a day.",
                color = Muted, fontSize = 12.sp,
            )
        }
    }
    (listOf(VoiceChoice("", "Phone's default voice")) + voices).forEach { voice ->
        Row(
            Modifier.fillMaxWidth().clickable {
                chosen = voice.name
                if (natural) {
                    natural = false
                    BuddyService.instance?.useNaturalVoice(false)
                }
                BuddyService.instance?.useVoice(voice.name)
            }.padding(vertical = 6.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            RadioButton(selected = !natural && chosen == voice.name, onClick = null)
            Spacer(Modifier.width(8.dp))
            Text(voice.label, color = Pal.text, fontSize = 15.sp)
        }
    }
}


/** Written notice and consent before a voiceprint is made (Biometric Information Privacy Policy, Illinois BIPA). */
@Composable
private fun VoiceConsent(policyUrl: String, onAgree: () -> Unit, onCancel: () -> Unit) {
    var ticked by remember { mutableStateOf(false) }
    val uri = androidx.compose.ui.platform.LocalUriHandler.current
    androidx.compose.material3.AlertDialog(
        onDismissRequest = onCancel,
        title = { Text("Voice match uses your voiceprint") },
        text = {
            Column(Modifier.verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Text("To recognize your voice, Buddy will create a voiceprint: numbers describing how your voice " +
                    "sounds, made from five sentences you read. This is biometric information.", fontSize = 14.sp)
                Text("• Why: only to recognize your voice in Talk mode, so Buddy answers you and ignores other voices.",
                    fontSize = 14.sp)
                Text("• Where: stored encrypted on Buddy's server. Never sold or shared, and never used for ads.",
                    fontSize = 14.sp)
                Text("• How long: until you turn voice match off or say \"forget my voice\", after 12 months " +
                    "without use, or at most 3 years after you last use Buddy. Whichever comes first.", fontSize = 14.sp)
                Text("Voice match is optional. Buddy works without it.", fontSize = 14.sp)
                if (policyUrl.isNotBlank()) {
                    Text("Read the Biometric Information Privacy Policy", color = Pal.link, fontSize = 14.sp,
                        modifier = Modifier.clickable { runCatching { uri.openUri(policyUrl) } })
                }
                Row(verticalAlignment = Alignment.CenterVertically, modifier = Modifier.clickable { ticked = !ticked }) {
                    androidx.compose.material3.Checkbox(checked = ticked, onCheckedChange = { ticked = it })
                    Text("I have read the Biometric Information Privacy Policy, and I consent to Buddy Labs " +
                        "collecting, storing and using my voiceprint as described.", fontSize = 13.sp)
                }
            }
        },
        confirmButton = { Button(onClick = onAgree, enabled = ticked) { Text("I agree") } },
        dismissButton = { TextButton(onClick = onCancel) { Text("Not now") } },
    )
}
