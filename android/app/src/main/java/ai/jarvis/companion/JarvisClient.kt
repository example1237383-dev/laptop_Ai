package ai.jarvis.companion

import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import org.json.JSONObject
import java.util.concurrent.TimeUnit

/**
 * Talks to the desktop JARVIS server.
 *
 * Pairing is a one-time POST that returns an AES-GCM sealed handover containing
 * this phone's device secret; afterwards the phone reconnects on its own using
 * the encrypted WebSocket channel (`/ws/device`).
 */
class JarvisClient(private val store: PairingStore) {

    private val http: OkHttpClient = OkHttpClient.Builder()
        .connectTimeout(8, TimeUnit.SECONDS)
        .readTimeout(0, TimeUnit.MILLISECONDS) // long-lived socket
        .pingInterval(25, TimeUnit.SECONDS)
        .build()

    private var socket: WebSocket? = null
    private var channelKey: ByteArray? = null

    var listener: Listener? = null

    interface Listener {
        fun onState(state: String)
        fun onMessage(text: String, provider: String?, online: Boolean?)
        fun onEvent(kind: String, payload: JSONObject)
        fun onError(message: String)
    }

    // ------------------------------------------------------------------ pairing
    /**
     * Claim a QR pairing token.
     *
     * @param qrPayload the JSON string scanned from the desktop's QR code.
     * @return the handover JSON (device_id, device_secret, channel_fingerprint).
     */
    fun pair(qrPayload: String, deviceName: String): JSONObject {
        val qr = JSONObject(qrPayload)
        require(qr.optString("app") == "jarvis-pair") { "This QR code is not a JARVIS pairing code." }

        val candidates = mutableListOf<String>()
        qr.optJSONArray("urls")?.let { array ->
            for (index in 0 until array.length()) candidates.add(array.optString(index))
        }
        qr.optString("url").takeIf { it.isNotBlank() }?.let { if (it !in candidates) candidates.add(it) }

        val body = JSONObject()
            .put("token", qr.getString("token"))
            .put("device_name", deviceName)
            .put("platform", "android")
            .toString()
            .toRequestBody(JSON.toMedia)

        var lastError: Exception? = null
        for (base in candidates) {
            try {
                val request = Request.Builder()
                    .url(base.trimEnd('/') + "/api/pairing/claim")
                    .post(body)
                    .build()
                http.newCall(request).execute().use { response ->
                    val text = response.body?.string().orEmpty()
                    if (!response.isSuccessful) {
                        throw IllegalStateException(describeError(response, text))
                    }
                    val claim = JSONObject(text)
                    val sealed = claim.getJSONObject("encrypted")
                    val key = JarvisCrypto.pairingKey(qr.getString("key"))
                    // The handover is sealed with the pairing key and AAD "pair".
                    val plaintext = JarvisCrypto.decrypt(
                        key,
                        sealed.getString("nonce"),
                        sealed.getString("ciphertext"),
                        "pair".toByteArray(Charsets.UTF_8)
                    )
                    val handover = JSONObject(String(plaintext, Charsets.UTF_8))
                    store.save(handover, base, deviceName)
                    return handover
                }
            } catch (exc: Exception) {
                lastError = exc
            }
        }
        throw lastError ?: IllegalStateException("Could not reach the desktop. Check you are on the same Wi-Fi.")
    }

    /** Verify the desktop is reachable and paired before opening the socket. */
    fun health(baseUrl: String): JSONObject {
        val request = Request.Builder().url(baseUrl.trimEnd('/') + "/api/health").get().build()
        http.newCall(request).execute().use { response ->
            val text = response.body?.string().orEmpty()
            if (!response.isSuccessful) throw IllegalStateException(describeError(response, text))
            return JSONObject(text)
        }
    }

    // ------------------------------------------------------------------- socket
    fun connect() {
        val base = store.baseUrl
        if (!store.isPaired || base.isBlank()) {
            listener?.onError("Pair with the desktop first.")
            return
        }
        channelKey = JarvisCrypto.channelKey(store.deviceSecret)
        val wsUrl = base.trimEnd('/')
            .replaceFirst("https://", "wss://")
            .replaceFirst("http://", "ws://") +
            "/ws/device?device_id=" + store.deviceId + "&secret=" + store.deviceSecret

        listener?.onState("connecting")
        val request = Request.Builder().url(wsUrl).build()
        socket = http.newWebSocket(request, object : WebSocketListener() {
            override fun onOpen(webSocket: WebSocket, response: Response) {
                listener?.onState("connected")
            }

            override fun onMessage(webSocket: WebSocket, text: String) {
                try {
                    val frame = JSONObject(text)
                    val key = channelKey
                    val payload = if (frame.has("ciphertext") && key != null) {
                        JSONObject(
                            JarvisCrypto.decryptFrame(
                                key,
                                frame.getString("nonce"),
                                frame.getString("ciphertext")
                            )
                        )
                    } else {
                        frame
                    }
                    dispatch(payload)
                } catch (exc: Exception) {
                    listener?.onError("Could not read a frame from the desktop: ${exc.message}")
                }
            }

            override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) {
                listener?.onState("disconnected")
                listener?.onError(t.message ?: "Connection lost.")
            }

            override fun onClosed(webSocket: WebSocket, code: Int, reason: String) {
                listener?.onState(if (code == 4401) "revoked" else "disconnected")
            }
        })
    }

    private fun dispatch(payload: JSONObject) {
        when (payload.optString("type")) {
            "reply" -> listener?.onMessage(
                payload.optString("text"),
                payload.optString("provider").takeIf { it.isNotBlank() },
                if (payload.has("online")) payload.optBoolean("online") else null
            )
            "error" -> listener?.onError(payload.optString("message", "Desktop reported an error."))
            else -> listener?.onEvent(payload.optString("type", "event"), payload)
        }
    }

    fun disconnect() {
        socket?.close(1000, "user disconnect")
        socket = null
        listener?.onState("disconnected")
    }

    // ------------------------------------------------------------------- frames
    private fun send(payload: JSONObject): Boolean {
        val key = channelKey
        val frame = if (key != null) JarvisCrypto.encryptFrame(key, payload.toString()) else payload.toString()
        return socket?.send(frame) ?: false
    }

    fun sendCommand(text: String): Boolean =
        send(JSONObject().put("type", "command").put("text", text))

    fun sendPing(): Boolean = send(JSONObject().put("type", "ping"))

    fun sendBattery(level: Int, charging: Boolean): Boolean =
        send(JSONObject().put("type", "battery").put("level", level).put("charging", charging))

    fun sendText(text: String): Boolean =
        send(JSONObject().put("type", "share_text").put("text", text))

    fun sendNotification(title: String, body: String): Boolean =
        send(JSONObject().put("type", "notification").put("title", title).put("body", body))

    fun sendFile(name: String, bytes: ByteArray, note: String = ""): Boolean =
        send(
            JSONObject()
                .put("type", "file")
                .put("name", name)
                .put("data", JarvisCrypto.b64e(bytes))
                .put("note", note)
        )

    // ------------------------------------------------------------------ helpers
    private fun describeError(response: Response, body: String): String {
        val detail = runCatching { JSONObject(body).optString("detail") }.getOrNull()
        return when (response.code) {
            401 -> "This phone is no longer paired. Scan a new QR code."
            403 -> "The desktop refused this request."
            404 -> "The desktop is running an older version of JARVIS."
            else -> detail?.takeIf { it.isNotBlank() } ?: "Desktop returned HTTP ${response.code}."
        }
    }

    private object JSON {
        val toMedia = "application/json; charset=utf-8".toMediaType()
    }
}
