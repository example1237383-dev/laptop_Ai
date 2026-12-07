package ai.jarvis.companion

import java.security.SecureRandom
import javax.crypto.Cipher
import javax.crypto.Mac
import javax.crypto.spec.GCMParameterSpec
import javax.crypto.spec.SecretKeySpec
import android.util.Base64

/**
 * Byte-compatible implementation of the desktop's crypto primitives
 * (`jarvis/devices/crypto.py`).
 *
 * * AES-256-GCM, 12-byte nonce, 16-byte tag — payloads travel as
 *   `{"nonce": b64url, "ciphertext": b64url}`.
 * * HKDF-SHA256 with `salt = "jarvis"` and
 *   `info = "jarvis-device-channel-v1"` derives the channel key from the
 *   device secret handed over during pairing.
 * * Base64 is URL-safe and unpadded on both sides.
 */
object JarvisCrypto {

    private const val CHANNEL_INFO = "jarvis-device-channel-v1"
    private const val SALT = "jarvis"
    private const val GCM_TAG_BITS = 128
    private const val NONCE_BYTES = 12
    private val random = SecureRandom()

    // ------------------------------------------------------------------ base64
    fun b64e(data: ByteArray): String =
        Base64.encodeToString(data, Base64.URL_SAFE or Base64.NO_PADDING or Base64.NO_WRAP)

    fun b64d(text: String): ByteArray =
        Base64.decode(text, Base64.URL_SAFE or Base64.NO_PADDING or Base64.NO_WRAP)

    // -------------------------------------------------------------------- HKDF
    /** HKDF-SHA256 extract-then-expand, matching Python's cryptography HKDF. */
    fun hkdf(ikm: ByteArray, info: String = CHANNEL_INFO, length: Int = 32): ByteArray {
        val mac = Mac.getInstance("HmacSHA256")
        mac.init(SecretKeySpec(SALT.toByteArray(Charsets.UTF_8), "HmacSHA256"))
        val prk = mac.doFinal(ikm)

        val infoBytes = info.toByteArray(Charsets.UTF_8)
        var previous = ByteArray(0)
        val output = ArrayList<Byte>(length)
        var counter = 1
        while (output.size < length) {
            mac.init(SecretKeySpec(prk, "HmacSHA256"))
            mac.update(previous)
            mac.update(infoBytes)
            mac.update(byteArrayOf(counter.toByte()))
            previous = mac.doFinal()
            for (byte in previous) {
                if (output.size < length) output.add(byte)
            }
            counter += 1
        }
        return output.toByteArray()
    }

    /** Channel key derived from the device secret stored after pairing. */
    fun channelKey(deviceSecret: String): ByteArray = hkdf(b64d(deviceSecret))

    /** Key used only to open the pairing handover payload. */
    fun pairingKey(pairingKeyB64: String): ByteArray = b64d(pairingKeyB64)

    // ------------------------------------------------------------------- AES-GCM
    fun encrypt(key: ByteArray, plaintext: ByteArray, aad: ByteArray = ByteArray(0)): Pair<String, String> {
        val nonce = ByteArray(NONCE_BYTES).also { random.nextBytes(it) }
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.ENCRYPT_MODE, SecretKeySpec(key, "AES"), GCMParameterSpec(GCM_TAG_BITS, nonce))
        if (aad.isNotEmpty()) cipher.updateAAD(aad)
        return b64e(nonce) to b64e(cipher.doFinal(plaintext))
    }

    fun decrypt(key: ByteArray, nonceB64: String, ciphertextB64: String, aad: ByteArray = ByteArray(0)): ByteArray {
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(
            Cipher.DECRYPT_MODE,
            SecretKeySpec(key, "AES"),
            GCMParameterSpec(GCM_TAG_BITS, b64d(nonceB64))
        )
        if (aad.isNotEmpty()) cipher.updateAAD(aad)
        return cipher.doFinal(b64d(ciphertextB64))
    }

    /** Wrap a JSON body as an encrypted frame for the device socket. */
    fun encryptFrame(channelKey: ByteArray, json: String): String {
        val (nonce, ciphertext) = encrypt(channelKey, json.toByteArray(Charsets.UTF_8))
        return """{"nonce":"$nonce","ciphertext":"$ciphertext"}"""
    }

    fun decryptFrame(channelKey: ByteArray, nonce: String, ciphertext: String): String =
        String(decrypt(channelKey, nonce, ciphertext), Charsets.UTF_8)

    /** Short human-checkable fingerprint shown on both devices. */
    fun fingerprint(deviceSecret: String): String {
        val digest = java.security.MessageDigest.getInstance("SHA-256").digest(deviceSecret.toByteArray(Charsets.UTF_8))
        val hex = digest.joinToString("") { "%02x".format(it) }.uppercase()
        return hex.chunked(4).take(4).joinToString(" ")
    }
}
