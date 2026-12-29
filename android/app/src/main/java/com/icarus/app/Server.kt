package com.icarus.app

import android.content.Context
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.Base64
import androidx.core.content.edit
import java.net.URI
import java.security.KeyStore
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

data class Server(val url: String, val token: String)

object ServerUrl {
    /**
     * Normalise l'adresse, ou explique pourquoi elle est refusée.
     *
     * Le jeton donne la main sur le bot : on ne l'envoie en clair que vers un réseau
     * privé ou un tunnel Tailscale (100.64.0.0/10, déjà chiffré).
     */
    fun parse(input: String): Result<String> = runCatching {
        val text = input.trim().trimEnd('/')
        require(text.isNotEmpty()) { "Indiquez l'adresse du serveur" }
        val uri = runCatching { URI(if (':' in text && "//" in input) text else "https://$text") }.getOrNull()
        val host = uri?.host
        require(uri != null && host != null && uri.scheme in setOf("http", "https") && uri.userInfo == null) {
            "Adresse invalide"
        }
        require(uri.scheme == "https" || isPrivate(host)) {
            "En HTTP, le jeton circulerait en clair sur Internet. Utilisez https:// ou un tunnel."
        }
        "${uri.scheme}://$host" + if (uri.port > 0) ":${uri.port}" else ""
    }

    private fun isPrivate(host: String): Boolean {
        if (host == "localhost" || host.endsWith(".ts.net")) return true
        val b = host.split(".").map { it.toIntOrNull() ?: return false }
        if (b.size != 4 || b.any { it !in 0..255 }) return false
        return b[0] == 10 || b[0] == 127 ||
            (b[0] == 192 && b[1] == 168) ||
            (b[0] == 172 && b[1] in 16..31) ||
            (b[0] == 100 && b[1] in 64..127)
    }
}

/** Réglages locaux ; le jeton est chiffré par une clé qui ne quitte pas le Keystore. */
class Settings(context: Context) {
    private val prefs = context.getSharedPreferences("icarus", Context.MODE_PRIVATE)

    var server: Server?
        get() {
            val url = prefs.getString("url", null) ?: return null
            val sealed = prefs.getString("token", null) ?: return null
            // Clé perdue (restauration, réinitialisation) : on redemande le jeton.
            val token = runCatching { decrypt(sealed) }.getOrNull() ?: return null
            return Server(url, token)
        }
        set(value) = prefs.edit {
            if (value == null) {
                clear()
            } else {
                putString("url", value.url)
                putString("token", encrypt(value.token))
                remove("last_event")
            }
        }

    /** Dernier événement déjà notifié ; -1 tant qu'on n'a jamais regardé. */
    var lastEventId: Long
        get() = prefs.getLong("last_event", -1)
        set(value) = prefs.edit { putLong("last_event", value) }

    var failures: Int
        get() = prefs.getInt("failures", 0)
        set(value) = prefs.edit { putInt("failures", value) }

    private fun key(): SecretKey {
        val store = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
        (store.getKey(ALIAS, null) as? SecretKey)?.let { return it }
        return KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore").run {
            init(
                KeyGenParameterSpec.Builder(
                    ALIAS, KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT,
                ).setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                    .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE).build(),
            )
            generateKey()
        }
    }

    private fun encrypt(text: String): String {
        val cipher = Cipher.getInstance(ALGO).apply { init(Cipher.ENCRYPT_MODE, key()) }
        return Base64.encodeToString(cipher.iv + cipher.doFinal(text.toByteArray()), Base64.NO_WRAP)
    }

    private fun decrypt(sealed: String): String {
        val raw = Base64.decode(sealed, Base64.NO_WRAP)
        val cipher = Cipher.getInstance(ALGO)
        cipher.init(Cipher.DECRYPT_MODE, key(), GCMParameterSpec(128, raw, 0, IV))
        return String(cipher.doFinal(raw, IV, raw.size - IV))
    }

    private companion object {
        const val ALIAS = "icarus_token"
        const val ALGO = "AES/GCM/NoPadding"
        const val IV = 12
    }
}
