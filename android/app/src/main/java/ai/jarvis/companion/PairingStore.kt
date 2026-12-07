package ai.jarvis.companion

import android.content.Context
import android.content.SharedPreferences
import androidx.security.crypto.EncryptedSharedPreferences
import androidx.security.crypto.MasterKey
import org.json.JSONObject

/**
 * Persists the pairing result so the phone never has to pair twice.
 *
 * The device secret is what authenticates this phone on the desktop, so it is
 * stored with [EncryptedSharedPreferences] (AES-256-GCM, key in the Android
 * Keystore). Nothing is written to plain-text storage or to logs.
 */
class PairingStore(context: Context) {

    private val prefs: SharedPreferences

    init {
        val masterKey = MasterKey.Builder(context)
            .setKeyScheme(MasterKey.KeyScheme.AES256_GCM)
            .build()
        prefs = EncryptedSharedPreferences.create(
            context,
            "jarvis_pairing",
            masterKey,
            EncryptedSharedPreferences.PrefKeyEncryptionScheme.AES256_SIV,
            EncryptedSharedPreferences.PrefValueEncryptionScheme.AES256_GCM
        )
    }

    val isPaired: Boolean
        get() = prefs.getString(KEY_DEVICE_ID, null) != null && prefs.getString(KEY_SECRET, null) != null

    val baseUrl: String
        get() = prefs.getString(KEY_URL, "") ?: ""

    val deviceId: String
        get() = prefs.getString(KEY_DEVICE_ID, "") ?: ""

    val deviceSecret: String
        get() = prefs.getString(KEY_SECRET, "") ?: ""

    val deviceName: String
        get() = prefs.getString(KEY_NAME, "Android phone") ?: "Android phone"

    val fingerprint: String
        get() = prefs.getString(KEY_FINGERPRINT, "") ?: ""

    /** Remember the desktop URL even before pairing, so the UI can show it. */
    fun rememberUrl(url: String) {
        prefs.edit().putString(KEY_URL, url.trimEnd('/')).apply()
    }

    fun save(claim: JSONObject, baseUrl: String, deviceName: String) {
        prefs.edit()
            .putString(KEY_URL, baseUrl.trimEnd('/'))
            .putString(KEY_DEVICE_ID, claim.optString("device_id"))
            .putString(KEY_SECRET, claim.optString("device_secret"))
            .putString(KEY_NAME, claim.optString("device_name", deviceName))
            .putString(KEY_FINGERPRINT, claim.optString("channel_fingerprint"))
            .apply()
    }

    /** Remove this phone's credentials; the desktop entry can be revoked separately. */
    fun forget() {
        val url = baseUrl
        prefs.edit().clear().putString(KEY_URL, url).apply()
    }

    private companion object {
        const val KEY_URL = "base_url"
        const val KEY_DEVICE_ID = "device_id"
        const val KEY_SECRET = "device_secret"
        const val KEY_NAME = "device_name"
        const val KEY_FINGERPRINT = "fingerprint"
    }
}
