package ai.jarvis.companion

import android.Manifest
import android.content.Intent
import android.content.pm.PackageManager
import android.os.BatteryManager
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import androidx.activity.ComponentActivity
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.core.content.ContextCompat
import com.journeyapps.barcodescanner.ScanContract
import com.journeyapps.barcodescanner.ScanOptions
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONObject

/** JARVIS holographic palette, matching the desktop interface. */
private val Void = Color(0xFF04070F)
private val Navy = Color(0xFF071426)
private val Accent = Color(0xFF3FD0FF)
private val AccentDim = Color(0xFF1B6E8C)
private val TextMain = Color(0xFFE6F4FF)
private val TextMuted = Color(0xFF7FA6BF)

class MainActivity : ComponentActivity() {

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContent {
            MaterialTheme(
                colorScheme = darkColorScheme(
                    background = Void,
                    surface = Navy,
                    primary = Accent,
                    onBackground = TextMain,
                    onSurface = TextMain
                )
            ) {
                Surface(color = Void, modifier = Modifier.fillMaxSize()) {
                    JarvisApp()
                }
            }
        }
    }
}

private data class ChatLine(val from: String, val text: String, val meta: String = "")

@Composable
private fun JarvisApp() {
    val context = LocalContext.current
    val store = remember { PairingStore(context) }
    val client = remember { JarvisClient(store) }

    var paired by remember { mutableStateOf(store.isPaired) }
    var state by remember { mutableStateOf(if (store.isPaired) "idle" else "unpaired") }
    var error by remember { mutableStateOf<String?>(null) }
    var baseUrl by remember { mutableStateOf(store.baseUrl) }
    var fingerprint by remember { mutableStateOf(store.fingerprint) }
    var battery by remember { mutableStateOf("--") }
    var deviceLabel by remember { mutableStateOf(store.deviceName) }
    var input by remember { mutableStateOf("") }
    var events by remember { mutableStateOf(listOf<String>()) }
    val lines = remember { mutableStateListOf<ChatLine>() }

    // Battery reporting so the desktop dashboard can show the phone's charge.
    fun refreshBattery() {
        val manager = context.getSystemService(BatteryManager::class.java)
        val level = manager?.getIntProperty(BatteryManager.BATTERY_PROPERTY_CAPACITY) ?: -1
        val charging = manager?.isCharging ?: false
        if (level >= 0) {
            battery = "$level%${if (charging) " charging" else ""}"
            if (store.isPaired) client.sendBattery(level, charging)
        }
    }

    DisposableEffect(store.isPaired) {
        client.listener = object : JarvisClient.Listener {
            override fun onState(newState: String) { state = newState }
            override fun onMessage(text: String, provider: String?, online: Boolean?) {
                val meta = listOfNotNull(provider, online?.let { if (it) "online" else "offline" })
                    .joinToString(" • ")
                lines.add(ChatLine("JARVIS", text, meta))
            }
            override fun onEvent(kind: String, payload: JSONObject) {
                events = (listOf("$kind: ${payload.optString("name", payload.optString("title", ""))}") + events).take(20)
            }
            override fun onError(message: String) { error = message }
        }
        if (store.isPaired) {
            client.connect()
            refreshBattery()
        }
        onDispose { client.disconnect() }
    }

    val scanLauncher = rememberLauncherForActivityResult(ScanContract()) { result ->
        val contents = result.contents ?: return@rememberLauncherForActivityResult
        error = null
        // Pairing touches the network: keep it off the main thread.
        // Pairing touches the network: keep it off the main thread, and marshal
        // results back to the UI thread through a main-looper Handler (the
        // composable has no Activity scope of its own).
        val main = Handler(Looper.getMainLooper())
        Thread {
            runCatching { client.pair(contents, "${Build.MANUFACTURER} ${Build.MODEL}") }
                .onSuccess {
                    main.post {
                        paired = true
                        baseUrl = store.baseUrl
                        fingerprint = store.fingerprint
                        deviceLabel = store.deviceName
                        client.connect()
                    }
                }
                .onFailure { failure ->
                    main.post { error = failure.message ?: "Pairing failed." }
                }
        }.start()
    }

    val notificationPermission = rememberLauncherForActivityResult(
        ActivityResultContracts.RequestPermission()
    ) { }

    LaunchedEffect(Unit) {
        if (ContextCompat.checkSelfPermission(context, Manifest.permission.CAMERA)
            != PackageManager.PERMISSION_GRANTED
        ) {
            notificationPermission.launch(Manifest.permission.CAMERA)
        }
    }

    Column(
        modifier = Modifier
            .fillMaxSize()
            .background(Brush.verticalGradient(listOf(Void, Navy)))
            .padding(16.dp)
    ) {
        Header(state = state, battery = battery)

        if (!paired) {
            Spacer(Modifier.height(18.dp))
            PairingCard(
                baseUrl = baseUrl,
                error = error,
                onScan = {
                    scanLauncher.launch(
                        ScanOptions()
                            .setDesiredBarcodeFormats(ScanOptions.QR_CODE)
                            .setPrompt("Scan the QR code on the JARVIS desktop")
                            .setBeepEnabled(false)
                            .setOrientationLocked(false)
                    )
                }
            )
        } else {
            StatusRow(state = state, url = baseUrl, fingerprint = fingerprint, device = deviceLabel)
            Spacer(Modifier.height(12.dp))
            ChatList(lines, modifier = Modifier.weight(1f))
            error?.let {
                Text(it, color = MaterialTheme.colorScheme.error, fontSize = 12.sp)
                Spacer(Modifier.height(6.dp))
            }
            Composer(
                input = input,
                onInput = { input = it },
                onSend = {
                    val text = input.trim()
                    if (text.isNotEmpty()) {
                        lines.add(ChatLine("You", text))
                        client.sendCommand(text)
                        input = ""
                    }
                }
            )
            Spacer(Modifier.height(8.dp))
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                OutlinedButton(onClick = { refreshBattery() }) { Text("Battery") }
                OutlinedButton(onClick = { client.sendPing() }) { Text("Ping") }
                OutlinedButton(onClick = {
                    client.disconnect()
                    store.forget()
                    paired = false
                    state = "unpaired"
                }) { Text("Unpair") }
            }
            if (events.isNotEmpty()) {
                Spacer(Modifier.height(10.dp))
                Text("Desktop events", color = TextMuted, fontSize = 12.sp)
                LazyColumn(modifier = Modifier.height(90.dp)) {
                    items(events) { Text("• $it", color = TextMuted, fontSize = 11.sp) }
                }
            }
        }
    }
}

@Composable
private fun Header(state: String, battery: String) {
    Row(verticalAlignment = Alignment.CenterVertically) {
        Box(
            modifier = Modifier
                .size(46.dp)
                .background(Brush.radialGradient(listOf(Accent, AccentDim)), RoundedCornerShape(50))
        )
        Spacer(Modifier.width(12.dp))
        Column {
            Text("J.A.R.V.I.S", color = TextMain, fontSize = 20.sp, fontWeight = FontWeight.SemiBold)
            Text("Companion • $state • battery $battery", color = TextMuted, fontSize = 12.sp)
        }
    }
}

@Composable
private fun PairingCard(baseUrl: String, error: String?, onScan: () -> Unit) {
    Card(
        colors = CardDefaults.cardColors(containerColor = Navy),
        shape = RoundedCornerShape(18.dp),
        modifier = Modifier.fillMaxWidth()
    ) {
        Column(Modifier.padding(18.dp).verticalScroll(rememberScrollState())) {
            Text("Connect your phone", color = TextMain, fontSize = 17.sp, fontWeight = FontWeight.SemiBold)
            Spacer(Modifier.height(8.dp))
            Text(
                "1. Open JARVIS on your Windows PC.\n" +
                    "2. Go to Devices and show the pairing QR code.\n" +
                    "3. Scan it here. Pairing is remembered, so this is needed once.",
                color = TextMuted, fontSize = 13.sp
            )
            Spacer(Modifier.height(16.dp))
            Button(onClick = onScan, modifier = Modifier.fillMaxWidth()) {
                Text("Scan pairing QR code")
            }
            if (baseUrl.isNotBlank()) {
                Spacer(Modifier.height(10.dp))
                Text("Last desktop: $baseUrl", color = TextMuted, fontSize = 11.sp)
            }
            error?.let {
                Spacer(Modifier.height(10.dp))
                Text(it, color = MaterialTheme.colorScheme.error, fontSize = 12.sp)
            }
        }
    }
}

@Composable
private fun StatusRow(state: String, url: String, fingerprint: String, device: String) {
    Card(
        colors = CardDefaults.cardColors(containerColor = Navy),
        shape = RoundedCornerShape(14.dp),
        modifier = Modifier.fillMaxWidth()
    ) {
        Column(Modifier.padding(12.dp)) {
            Text("$device • $state", color = TextMain, fontSize = 13.sp)
            Text(url, color = TextMuted, fontSize = 11.sp)
            if (fingerprint.isNotBlank()) {
                Text("channel $fingerprint", color = AccentDim, fontSize = 11.sp)
            }
        }
    }
}

@Composable
private fun ChatList(lines: List<ChatLine>, modifier: Modifier = Modifier) {
    LazyColumn(modifier = modifier.fillMaxWidth(), reverseLayout = false) {
        items(lines) { line ->
            val mine = line.from == "You"
            Column(Modifier.fillMaxWidth().padding(vertical = 4.dp)) {
                Text(
                    line.from,
                    color = if (mine) TextMuted else Accent,
                    fontSize = 11.sp,
                    fontWeight = FontWeight.SemiBold
                )
                Text(line.text, color = TextMain, fontSize = 14.sp)
                if (line.meta.isNotBlank()) Text(line.meta, color = TextMuted, fontSize = 10.sp)
            }
        }
    }
}

@Composable
private fun Composer(input: String, onInput: (String) -> Unit, onSend: () -> Unit) {
    Row(verticalAlignment = Alignment.CenterVertically) {
        OutlinedTextField(
            value = input,
            onValueChange = onInput,
            modifier = Modifier.weight(1f),
            placeholder = { Text("Ask JARVIS…", color = TextMuted) },
            keyboardOptions = KeyboardOptions(imeAction = ImeAction.Send),
            keyboardActions = KeyboardActions(onSend = { onSend() }),
            singleLine = true
        )
        Spacer(Modifier.width(8.dp))
        Button(onClick = onSend) { Text("Send") }
    }
}
