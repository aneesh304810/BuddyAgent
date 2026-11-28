package app.buddy

import android.Manifest
import android.app.Activity
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Bundle
import android.os.SystemClock
import androidx.activity.ComponentActivity
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import com.google.mlkit.vision.text.latin.TextRecognizerOptions
import com.google.mlkit.vision.text.TextRecognition
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import android.graphics.Bitmap
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.material3.MaterialTheme
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.Spacer
import androidx.activity.result.ActivityResult
import androidx.camera.core.CameraSelector
import androidx.camera.core.ExperimentalGetImage
import androidx.camera.core.ImageAnalysis
import androidx.camera.core.ImageProxy
import androidx.camera.core.Preview
import androidx.camera.core.UseCase
import androidx.camera.lifecycle.ProcessCameraProvider
import androidx.camera.view.PreviewView
import androidx.compose.foundation.background
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.rememberScrollState
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.material3.Button
import androidx.compose.material3.ExtendedFloatingActionButton
import androidx.compose.material3.FilterChip
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clipToBounds
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalLifecycleOwner
import androidx.compose.ui.unit.dp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.core.content.ContextCompat
import com.google.mlkit.common.model.LocalModel
import com.google.mlkit.vision.barcode.BarcodeScannerOptions
import com.google.mlkit.vision.barcode.BarcodeScanning
import com.google.mlkit.vision.barcode.common.Barcode
import com.google.mlkit.vision.common.InputImage
import com.google.mlkit.vision.label.ImageLabeling
import com.google.mlkit.vision.label.custom.CustomImageLabelerOptions
import java.net.URLEncoder
import java.util.concurrent.Executors
import java.util.concurrent.atomic.AtomicBoolean
import java.util.concurrent.atomic.AtomicReference

/**
 * The Health screen: Buddy's health page (web/health.html) with a "Scan food" button over it. A scanned barcode or
 * a dish named from the camera opens Plan → Food with the matches; only the number or the dish's name goes to the
 * owner's server, never a picture.
 */
/**
 * The Groceries page (web/groceries.html): this week's plan and advice per item, to buy and My kitchen, grocery deals
 * and the coupons to clip in the stores' apps, and savings. Opened from Home, the Today strip's Use soon, Health and
 * Money; Scan food and the microphone float over it as on other screens.
 */
@Composable
fun GroceriesScreen(link: ServerLink?) {
    val view = remember { Jump.groceries.also { Jump.groceries = null } }
    BuddyPage(link, "groceries.html", if (view != null) "view=$view" else "")
}

@Composable
fun HealthScreen(link: ServerLink?) {
    // From elsewhere: a quick action on Home (Home.kt) opens a section (?section=food, bp) or the scanner, and a scan
    // made on another screen arrives with what it read (scanbarcode=…, scandish=…).
    val jump = remember { Jump.health.also { Jump.health = null } }
    var query by remember {
        mutableStateOf(when {
            jump == null || jump == "scan" -> ""
            jump.startsWith("scan") || jump.startsWith("section=") -> jump
            else -> "section=$jump"
        })
    }
    val scan = rememberFoodScanner { query = it }
    LaunchedEffect(jump) { if (jump == "scan" && link != null) scan() }
    if (link != null && NavLayout.v2) {
        // The redesign: Scan food (used most) and Log BP in a row under the page, so they never cover it, in place
        // of the microphone (health isn't spoken into the conversation).
        Column(Modifier.fillMaxSize()) {
            Box(Modifier.weight(1f).fillMaxWidth()) { key(query) { BuddyPage(link, "health.html", query) } }
            Row(Modifier.fillMaxWidth().padding(top = 8.dp, bottom = 8.dp), horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                Button(onClick = scan, modifier = Modifier.weight(1f).heightIn(min = 48.dp)) {
                    GlyphIcon(Glyph.SCAN, Pal.onChip, 18.dp)
                    Spacer(Modifier.width(8.dp))
                    Text("Scan food")
                }
                OutlinedButton(onClick = { query = "section=bp&t=" + System.currentTimeMillis() },
                    modifier = Modifier.weight(1f).heightIn(min = 48.dp)) {
                    GlyphIcon(Glyph.PULSE, Pal.link, 18.dp)
                    Spacer(Modifier.width(8.dp))
                    Text("Log BP", color = Pal.link)
                }
            }
        }
        return
    }
    Box(Modifier.fillMaxSize()) {
        key(query) { BuddyPage(link, "health.html", query) }
        if (link != null) {
            ExtendedFloatingActionButton(
                onClick = scan,
                // Beside Buddy's microphone button (56 dp in the same corner, 16 dp in), not under it.
                modifier = Modifier.align(Alignment.BottomEnd).padding(end = 88.dp, bottom = 16.dp),
                containerColor = Pal.accent, contentColor = Pal.onChip,
            ) { Text("Scan food") }
        }
    }
}

/** What the Health page needs from a scan: the barcode read, or the dish tapped (null when cancelled). A new address
 *  each time, so scanning the same thing twice still looks it up again. */
fun scanQuery(result: ActivityResult): String? {
    if (result.resultCode != Activity.RESULT_OK) return null
    val code = result.data?.getStringExtra(FoodScanActivity.BARCODE)
    val dish = result.data?.getStringExtra(FoodScanActivity.DISH)
    val plate = result.data?.getStringExtra(FoodScanActivity.DISHES)
    val read = result.data?.getStringExtra(FoodScanActivity.PLATE_READ)
    val shopped = result.data?.getStringExtra(FoodScanActivity.GROCERIES)
    val day = result.data?.getStringExtra(FoodScanActivity.PACK_DATE)?.takeIf { runCatching { java.time.LocalDate.parse(it) }.isSuccess }
    val stamp = "&t=" + System.currentTimeMillis()
    return when {
        !code.isNullOrBlank() -> "scanbarcode=" + URLEncoder.encode(code, "UTF-8") + (day?.let { "&packdate=$it" } ?: "") + stamp
        !read.isNullOrBlank() -> "scanplate=" + URLEncoder.encode(read, "UTF-8") + stamp
        !plate.isNullOrBlank() -> "scandishes=" + URLEncoder.encode(plate, "UTF-8") + stamp
        !dish.isNullOrBlank() -> "scandish=" + URLEncoder.encode(dish, "UTF-8") + stamp
        !shopped.isNullOrBlank() -> "section=groceries" + stamp
        else -> null
    }
}

/** Opens the scanner; [onResult] gets what it read. The phone shares where it is as the scan starts (when sharing is
 *  on in Settings), so the server can tell eating from shopping (scanmeal.py). */
@Composable
fun rememberFoodScanner(onResult: (String) -> Unit): () -> Unit {
    val context = LocalContext.current
    val launcher = rememberLauncherForActivityResult(ActivityResultContracts.StartActivityForResult()) { result ->
        scanQuery(result)?.let(onResult)
    }
    return remember(launcher) {
        {
            LocationShare.maybeSend(context, force = true)
            launcher.launch(Intent(context, FoodScanActivity::class.java))
        }
    }
}

/**
 * Reads a food pack's barcode, or suggests what a dish is, with the camera, on the phone. ML Kit's bundled barcode
 * scanner and Google's food classifier (assets/food_v1.tflite, Apache 2.0) both run here, offline: no picture is
 * kept or sent. The number, or the dish the owner taps, goes back to the Health screen.
 */
class FoodScanActivity : ComponentActivity() {
    companion object {
        const val BARCODE = "barcode"
        const val DISH = "dish"
        const val DISHES = "dishes"  // out: several taught foods seen on one plate, "|" between them (Plate.kt)
        const val PLATE_READ = "plateread"  // out: the foods the phone's own AI named, "name:grams|..." (PlateRead.kt)
        const val GROCERIES = "groceries"  // in: open in Groceries mode; out: a shopping trip ended (open Groceries)
        const val PACK_DATE = "packdate"   // out, with a barcode: the date on the pack, read in the same scan
    }

    private fun finishCode(code: String, day: java.time.LocalDate?) {
        if (code.isBlank() || !done.compareAndSet(false, true)) return
        val out = Intent().putExtra(BARCODE, code.trim())
        if (day != null) out.putExtra(PACK_DATE, day.toString())
        setResult(Activity.RESULT_OK, out)
        finish()
    }

    private val done = AtomicBoolean(false)

    private fun finishWith(key: String, value: String) {
        if (value.isBlank() || !done.compareAndSet(false, true)) return
        setResult(Activity.RESULT_OK, Intent().putExtra(key, value.trim()))
        finish()
    }

    override fun onDestroy() {
        PlateAI.close()
        super.onDestroy()
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val link = BuddyPrefs(this).link
        val shopping = intent.getBooleanExtra(GROCERIES, false)
        setContent {
            MaterialTheme(colorScheme = buddyColorScheme()) {
                ScanScreen(link, shopping, onCode = { code, day -> finishCode(code, day) }, onDish = { finishWith(DISH, it) },
                    onPlate = { finishWith(DISHES, PlateTally.join(it)) },
                    onPlateRead = { finishWith(PLATE_READ, PlateRead.join(it)) },
                    onCancel = { finish() }, onShopDone = { finishWith(GROCERIES, "1") })
            }
        }
    }
}

@Composable
private fun ScanScreen(link: ServerLink?, startShopping: Boolean, onCode: (String, java.time.LocalDate?) -> Unit,
                       onDish: (String) -> Unit, onPlate: (List<String>) -> Unit,
                       onPlateRead: (List<PlateFood>) -> Unit,
                       onCancel: () -> Unit, onShopDone: () -> Unit) {
    val context = LocalContext.current
    var allowed by remember {
        mutableStateOf(ContextCompat.checkSelfPermission(context, Manifest.permission.CAMERA) ==
            PackageManager.PERMISSION_GRANTED)
    }
    var asked by remember { mutableStateOf(false) }
    val ask = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { ok ->
        allowed = ok
        asked = true
    }
    // Barcode (look one up), Dish (suggest what's on the plate) or Groceries (shopping: the camera stays open, ShopScan.kt)
    var mode by remember { mutableStateOf(if (startShopping) GROCERIES_MODE else "barcode") }
    var picked by remember { mutableStateOf(startShopping) }
    val dishMode = mode == "dish"
    val shopMode = mode == GROCERIES_MODE
    val scope = rememberCoroutineScope()
    val shop = remember { ShopSession(link, scope) }
    LaunchedEffect(Unit) {  // at a store you marked, open in Groceries mode (the phone's place went to the server)
        if (link != null && !startShopping) {
            delay(1500)
            if (!picked && runCatching { GroceryApi.atStore(link) }.getOrDefault(false)) mode = GROCERIES_MODE
        }
    }
    LaunchedEffect(shopMode) { if (shopMode) shop.load() }
    // Barcode mode: one scan per product, so the date read on the pack while the scanner is open is this pack's
    val watch = remember { DateWatch() }
    val readFrame: (String?, String) -> Unit = { code, text ->
        if (shopMode) shop.frame(code, text) else {
            if (text.isNotBlank()) watch.saw(text, SystemClock.elapsedRealtime())
            if (code != null) onCode(code, watch.date)
        }
    }
    var typed by remember { mutableStateOf("") }
    var guesses by remember { mutableStateOf(listOf<Guess>()) }
    var problem by remember { mutableStateOf("") }
    val book = remember { DishBook(context) }
    val latest = remember { AtomicReference<FloatArray?>(null) }  // what the camera sees now, as numbers
    var taught by remember { mutableStateOf(book.names()) }
    var said by remember { mutableStateOf("") }
    var showTaught by remember { mutableStateOf(false) }
    var plate by remember { mutableStateOf(listOf<String>()) }   // taught foods seen together on the plate
    var leftOut by remember { mutableStateOf(setOf<String>()) } // the ones the owner unticked
    // What's on my plate?: the phone's own AI (PlateAI.kt) reads the last frame, on the phone
    val still = remember { AtomicReference<Pair<Bitmap, Int>?>(null) }
    var ai by remember { mutableStateOf<PlateAI.State?>(null) }
    var aiBusy by remember { mutableStateOf("") }
    var aiFoods by remember { mutableStateOf(listOf<PlateFood>()) }
    var aiOff by remember { mutableStateOf(setOf<String>()) }
    LaunchedEffect(dishMode) { if (dishMode && ai == null) ai = PlateAI.state() }
    Column(
        Modifier.fillMaxSize().background(Pal.bg).safeDrawingPadding().padding(16.dp),
        verticalArrangement = Arrangement.spacedBy(10.dp),
    ) {
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            FilterChip(selected = mode == "barcode", onClick = { mode = "barcode"; picked = true; typed = "" },
                label = { Text("Barcode") })
            FilterChip(selected = dishMode, onClick = { mode = "dish"; picked = true; typed = ""; guesses = emptyList(); said = ""; plate = emptyList(); leftOut = emptySet(); aiFoods = emptyList() },
                label = { Text("Dish") })
            FilterChip(selected = shopMode, onClick = { mode = GROCERIES_MODE; picked = true; typed = "" },
                label = { Text("Groceries") })
        }
        Text(
            if (dishMode) (if (ai == PlateAI.State.READY) "Get the whole plate in view and tap What's on my plate?: " +
                "your phone's own AI names each food and guesses how much, on the phone. No picture is kept or sent; " +
                "only the food names and grams go to your Buddy. Or tap a suggestion, or teach a food below."
                else "Point at the plate and tap the dish it is. Suggestions are made on your phone; no " +
                "picture is kept or sent. It doesn't know dosa, appam, avial, thoran, chapati, pita or grilled " +
                "chicken until you teach it: type the name and tap Teach, from 3 to 5 sides. Teach each food on " +
                "its own, close up, and a plate with several of them is recognised food by food.")
            else if (shopMode) "Shopping: scan each product. Buddy says if it's good for you, and Add puts it in your " +
                "groceries with the date on the pack and ticks it off your list. Only the barcode number is looked " +
                "up and only the date is kept; no picture is kept or sent."
            else "Point at the pack's barcode; the date on the pack is read in the same scan when it's in view. " +
                "Read on your phone: only the number is looked up. No picture is kept or sent.",
            color = Pal.dim,
        )
        if (allowed) {
            key(mode) {
                if (dishMode) {
                    DishCamera(book, latest, still, onGuesses = { guesses = it }, onProblem = { problem = it },
                        onPlate = { seen -> plate = seen },
                        modifier = Modifier.fillMaxWidth().weight(1f))
                } else {
                    ScanCamera(readFrame, Modifier.fillMaxWidth().weight(1f))
                }
            }
        } else {
            Box(Modifier.fillMaxWidth().weight(1f), contentAlignment = Alignment.Center) {
                Column(horizontalAlignment = Alignment.CenterHorizontally) {
                    Text(if (asked) "Camera access is off: type it below instead, or allow it in Settings."
                         else "Buddy needs the camera for this.", color = Pal.text)
                    if (!asked) Button(onClick = { ask.launch(Manifest.permission.CAMERA) }) { Text("Allow camera") }
                }
            }
        }
        if (dishMode) {
            if (problem.isNotEmpty()) Text(problem, color = Pal.bad)
            when (ai) {
                PlateAI.State.READY -> Button(
                    onClick = {
                        val frame = still.get()
                        if (frame == null) problem = "Point the camera at the plate first."
                        if (frame != null) scope.launch {
                            aiBusy = "Your phone's AI is looking at the plate…"
                            problem = ""
                            runCatching { PlateAI.read(frame.first, frame.second) }
                                .onSuccess { found ->
                                    aiFoods = found
                                    aiOff = emptySet()
                                    if (found.isEmpty()) problem = "The phone's AI didn't see food: get the whole plate in view and try again."
                                }
                                .onFailure { problem = "The phone's AI couldn't read it just now: try again, or type the foods below." }
                            aiBusy = ""
                        }
                    },
                    enabled = allowed && aiBusy.isEmpty(), modifier = Modifier.fillMaxWidth(),
                ) { Text("What's on my plate?") }
                PlateAI.State.DOWNLOADABLE -> OutlinedButton(
                    onClick = {
                        scope.launch {
                            aiBusy = "Getting your phone's food AI from Google (once)…"
                            val ok = PlateAI.download { bytes -> aiBusy = "Getting your phone's food AI from Google (once): ${bytes / 1_000_000} MB…" }
                            ai = if (ok) PlateAI.state() else PlateAI.State.DOWNLOADABLE
                            if (!ok) problem = "The download didn't finish: try again on Wi-Fi."
                            aiBusy = ""
                        }
                    },
                    enabled = aiBusy.isEmpty(), modifier = Modifier.fillMaxWidth(),
                ) { Text("Turn on What's on my plate? (one download)") }
                PlateAI.State.DOWNLOADING -> Text("Your phone is getting its food AI from Google: What's on my plate? " +
                    "appears here when it's ready.", color = Pal.dim)
                PlateAI.State.UNAVAILABLE -> Text("This phone's own AI can't read food photos yet (Google offers it " +
                    "on some phones only): teach your foods below instead.", color = Pal.dim)
                null -> {}
            }
            if (aiBusy.isNotEmpty()) Text(aiBusy, color = Pal.dim)
            if (aiFoods.isNotEmpty()) {  // the phone's AI named these: untick a wrong one, then check them
                val chosen = aiFoods.filter { it.name !in aiOff }
                Text("Your phone's AI sees", color = Pal.text, fontWeight = FontWeight.SemiBold)
                Row(Modifier.horizontalScroll(rememberScrollState()), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    aiFoods.forEach { f ->
                        FilterChip(selected = f.name !in aiOff,
                            onClick = { aiOff = if (f.name in aiOff) aiOff - f.name else aiOff + f.name },
                            label = { Text(if (f.grams > 0) "${f.name} · ${f.grams} g" else f.name) })
                    }
                }
                Button(onClick = { onPlateRead(chosen) }, enabled = chosen.isNotEmpty(), modifier = Modifier.fillMaxWidth()) {
                    Text("Check ${if (chosen.size == 1) "it" else "these ${chosen.size}"}: calories and is it good for me")
                }
                Text("The grams are the phone's guess: fix them with − and + on the next page.", color = Pal.dim)
            }
            if (plate.size >= 2) {  // several taught foods together: all of them in one tap
                val chosen = plate.filter { it !in leftOut }
                Text("On the plate", color = Pal.text, fontWeight = FontWeight.SemiBold)
                Row(Modifier.horizontalScroll(rememberScrollState()), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    plate.forEach { name ->
                        FilterChip(selected = name !in leftOut,
                            onClick = { leftOut = if (name in leftOut) leftOut - name else leftOut + name },
                            label = { Text(name) })
                    }
                }
                Button(onClick = { onPlate(chosen) }, enabled = chosen.isNotEmpty(), modifier = Modifier.fillMaxWidth()) {
                    Text(if (chosen.size == 1) "Add ${chosen[0]}" else "Add all ${chosen.size}")
                }
            }
            Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                guesses.forEach { g ->
                    OutlinedButton(onClick = { onDish(g.name) }, modifier = Modifier.fillMaxWidth()) {
                        Text(if (g.taught) "${g.name} · one you taught" else "${g.name} · ${(g.score * 100).toInt()}%")
                    }
                }
            }
        }
        if (shopMode) ShopPanel(shop, Modifier.fillMaxWidth())
        OutlinedTextField(
            value = typed,
            onValueChange = { v -> typed = if (dishMode) v.take(60) else v.filter { it.isDigit() }.take(14) },
            label = { Text(if (dishMode) "Or type the dish" else "Or type the numbers under the barcode") },
            singleLine = true, modifier = Modifier.fillMaxWidth(),
        )
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            Button(
                onClick = { if (dishMode) onDish(typed) else if (shopMode) { shop.scanned(typed); typed = "" } else onCode(typed, watch.date) },
                enabled = if (dishMode) typed.trim().length >= 2 else typed.length >= 8,
            ) { Text("Look up") }
            if (dishMode) {
                OutlinedButton(
                    onClick = {
                        val view = latest.get()
                        said = if (view == null) "Point the camera at the dish first." else {
                            val n = book.teach(typed, view)
                            taught = book.names()
                            if (n == 0) "That's the most dishes Buddy keeps: forget one first."
                            else "Saved view $n of ${typed.trim()}. Turn the plate or step to one side and tap Teach " +
                                "again: 3 to 5 views work best."
                        }
                    },
                    enabled = allowed && typed.trim().length >= 2,
                ) { Text("Teach") }
            }
            if (shopMode && shop.added > 0) Button(onClick = onShopDone) { Text("Done") }
            else OutlinedButton(onClick = onCancel) { Text(if (shopMode) "Done" else "Cancel") }
        }
        if (dishMode && said.isNotEmpty()) Text(said, color = Pal.dim)
        if (dishMode && taught.isNotEmpty()) {
            TextButton(onClick = { showTaught = !showTaught }) { Text("Dishes you taught (${taught.size})") }
            if (showTaught) {
                taught.forEach { (name, views) ->
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Text("$name · $views view${if (views == 1) "" else "s"}", color = Pal.text,
                            modifier = Modifier.weight(1f))
                        TextButton(onClick = { book.forget(name); taught = book.names() }) { Text("Forget") }
                    }
                }
                Text("Kept on this phone only, as numbers that describe each view, not pictures.",
                    color = Pal.dim)
            }
        }
    }
}

private const val GROCERIES_MODE = "groceries"

/** A suggestion for the dish in view: from the dishes the owner taught, or from Google's food classifier. */
private data class Guess(val name: String, val score: Float, val taught: Boolean)

/**
 * The camera preview with an analyzer on every frame (the latest only, when the analyzer is busy). Leaving it (or
 * switching between Barcode and Dish) lets go of the camera before its analyzer's thread stops. The preview is drawn
 * in the screen's own layout (TextureView): the faster SurfaceView isn't clipped to its box and, scaled to fill the
 * wide unfolded screen, covered the mode chips with black. When the camera can't start, it says so.
 */
@Composable
private fun CameraFeed(modifier: Modifier, analyze: (ImageProxy) -> Unit) {
    val context = LocalContext.current
    val owner = LocalLifecycleOwner.current
    var failed by remember { mutableStateOf("") }
    val worker = remember { Executors.newSingleThreadExecutor() }
    val bound = remember { arrayOfNulls<ProcessCameraProvider>(1) }
    val uses = remember { mutableListOf<UseCase>() }
    DisposableEffect(Unit) {
        onDispose {
            uses.filterIsInstance<ImageAnalysis>().forEach { it.clearAnalyzer() }
            runCatching { bound[0]?.unbind(*uses.toTypedArray()) }
            worker.shutdown()
        }
    }
    Box(modifier.clipToBounds(), contentAlignment = Alignment.Center) {
        AndroidView(
            modifier = Modifier.fillMaxSize(),
            factory = { ctx ->
                val view = PreviewView(ctx).apply {
                    implementationMode = PreviewView.ImplementationMode.COMPATIBLE
                    scaleType = PreviewView.ScaleType.FILL_CENTER
                }
                val providerFuture = ProcessCameraProvider.getInstance(ctx)
                providerFuture.addListener({
                    runCatching {
                        val provider = providerFuture.get()
                        val preview = Preview.Builder().build().also { it.setSurfaceProvider(view.surfaceProvider) }
                        val analysis = ImageAnalysis.Builder()
                            .setBackpressureStrategy(ImageAnalysis.STRATEGY_KEEP_ONLY_LATEST).build()
                        analysis.setAnalyzer(worker) { proxy -> analyze(proxy) }
                        provider.unbindAll()
                        provider.bindToLifecycle(owner, CameraSelector.DEFAULT_BACK_CAMERA, preview, analysis)
                        bound[0] = provider
                        uses.addAll(listOf(preview, analysis))
                    }.onFailure {
                        failed = "The camera couldn't start (another app may be using it). Close it and try again, " +
                            "or type the numbers below."
                    }
                }, ContextCompat.getMainExecutor(context))
                view
            },
        )
        if (failed.isNotEmpty()) Text(failed, color = Pal.text, modifier = Modifier.padding(16.dp))
    }
}

/**
 * The barcode in view and the words around it, read on the phone from the same frame by ML Kit's bundled barcode
 * scanner and text reader. The words are only searched for the date on the pack (PackDate.kt); no picture is kept or
 * sent. [onFrame] gets the barcode (null when none is in view) and the words, on the main thread.
 */
@androidx.annotation.OptIn(ExperimentalGetImage::class)
@Composable
private fun ScanCamera(onFrame: (String?, String) -> Unit, modifier: Modifier) {
    val scanner = remember {
        BarcodeScanning.getClient(
            BarcodeScannerOptions.Builder().setBarcodeFormats(
                Barcode.FORMAT_EAN_13, Barcode.FORMAT_EAN_8, Barcode.FORMAT_UPC_A, Barcode.FORMAT_UPC_E,
            ).build()
        )
    }
    val reader = remember { TextRecognition.getClient(TextRecognizerOptions.DEFAULT_OPTIONS) }
    DisposableEffect(Unit) { onDispose { scanner.close(); reader.close() } }
    CameraFeed(modifier) { proxy ->
        val image = proxy.image
        if (image == null) {
            proxy.close()
        } else {
            val input = InputImage.fromMediaImage(image, proxy.imageInfo.rotationDegrees)
            scanner.process(input).addOnCompleteListener { found ->
                val code = if (!found.isSuccessful) null else found.result.firstNotNullOfOrNull { c ->
                    c.rawValue?.takeIf { v -> v.isNotEmpty() && v.all { it.isDigit() } }
                }
                val words = runCatching { reader.process(input) }.getOrNull()
                if (words == null) {  // the reader was let go (the screen is closing)
                    proxy.close()
                } else {
                    words.addOnCompleteListener { read ->
                        try {
                            onFrame(code, if (read.isSuccessful) read.result.text else "")
                        } finally {
                            proxy.close()
                        }
                    }
                }
            }
        }
    }
}

/**
 * Suggestions a few times a second, on the phone: the dishes the owner taught (DishEmbedder and DishBook) first, then
 * Google's food classifier's likeliest. Each frame is copied, released to the camera, and dropped after use.
 */
@Composable
private fun DishCamera(
    book: DishBook,
    latest: AtomicReference<FloatArray?>,
    still: AtomicReference<Pair<Bitmap, Int>?>,
    onGuesses: (List<Guess>) -> Unit,
    onProblem: (String) -> Unit,
    onPlate: (List<String>) -> Unit,
    modifier: Modifier,
) {
    val context = LocalContext.current
    val tally = remember { PlateTally() }
    val names = remember {  // the model's English dish names, by output index (0 is "no dish")
        runCatching { context.assets.open("food_v1_labels_en.txt").bufferedReader().readLines() }.getOrDefault(emptyList())
    }
    val labeler = remember {
        runCatching {
            val model = LocalModel.Builder().setAssetFilePath("food_v1.tflite").build()
            ImageLabeling.getClient(
                CustomImageLabelerOptions.Builder(model).setConfidenceThreshold(0.05f).setMaxResultCount(4).build()
            )
        }.getOrNull()
    }
    val embedder = remember { runCatching { DishEmbedder(context) }.getOrNull() }
    DisposableEffect(Unit) {
        onDispose {
            labeler?.close()
            embedder?.close()
            latest.set(null)
            still.set(null)
        }
    }
    if (labeler == null && embedder == null) {
        LaunchedEffect(Unit) { onProblem("Dish suggestions aren't available on this phone: type the dish below.") }
        return
    }
    val last = remember { longArrayOf(0L) }
    CameraFeed(modifier) { proxy ->
        val now = SystemClock.elapsedRealtime()
        if (now - last[0] < 700) {
            proxy.close()
            return@CameraFeed
        }
        last[0] = now
        val rotation = proxy.imageInfo.rotationDegrees
        val frame = runCatching { proxy.toBitmap() }.getOrNull()
        proxy.close()
        if (frame == null) return@CameraFeed
        still.set(frame to rotation)  // for What's on my plate? (read on the phone, only when tapped)
        // The whole view (for Teach and the single-dish suggestions) and its nine parts (several foods on a plate)
        val parts = if (book.names().isEmpty()) null else runCatching { embedder?.parts(frame, rotation) }.getOrNull()
        val view = parts?.firstOrNull() ?: runCatching { embedder?.embed(frame, rotation) }.getOrNull()
        latest.set(view)
        if (parts != null && parts.size > 1) onPlate(tally.add(PlateTally.partsFound(parts.map { book.match(it) })))
        val mine = view?.let { book.match(it) }.orEmpty().map { (name, score) -> Guess(name, score, true) }
        if (labeler == null) {
            onGuesses(mine)
            return@CameraFeed
        }
        labeler.process(InputImage.fromBitmap(frame, rotation))
            .addOnSuccessListener { labels ->
                val theirs = labels.mapNotNull { l ->
                    val name = names.getOrNull(l.index)?.trim().takeUnless { it.isNullOrEmpty() } ?: l.text
                    if (l.index == 0 || name.startsWith("__") || name.startsWith("/g/")) null
                    else Guess(name, l.confidence, false)
                }.filter { g -> mine.none { it.name.equals(g.name, ignoreCase = true) } }
                onGuesses((mine + theirs).take(3))
            }
            .addOnFailureListener {
                onGuesses(mine)
                onProblem("Couldn't read the picture: type the dish below.")
            }
    }
}
