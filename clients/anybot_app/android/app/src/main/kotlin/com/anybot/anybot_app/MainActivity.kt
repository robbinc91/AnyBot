package com.anybot.anybot_app

import android.content.Intent
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.provider.OpenableColumns
import android.webkit.MimeTypeMap
import io.flutter.embedding.android.FlutterActivity
import io.flutter.embedding.engine.FlutterEngine
import io.flutter.plugin.common.MethodChannel
import java.io.File
import java.io.FileOutputStream
import java.util.UUID

class MainActivity : FlutterActivity() {
    companion object {
        private const val SHARE_CHANNEL = "com.anybot.anybot_app/share"
    }

    private var shareChannel: MethodChannel? = null
    private var initialSharePayload: Map<String, Any?>? = null

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        initialSharePayload = extractSharePayload(intent)
    }

    override fun configureFlutterEngine(flutterEngine: FlutterEngine) {
        super.configureFlutterEngine(flutterEngine)
        val channel = MethodChannel(flutterEngine.dartExecutor.binaryMessenger, SHARE_CHANNEL)
        shareChannel = channel
        channel.setMethodCallHandler { call, result ->
            when (call.method) {
                "getInitialShare" -> {
                    val payload = initialSharePayload
                    initialSharePayload = null
                    result.success(payload)
                }
                else -> result.notImplemented()
            }
        }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        val payload = extractSharePayload(intent)
        if (payload != null) {
            val channel = shareChannel
            if (channel != null) {
                channel.invokeMethod("onShareReceived", payload)
            } else {
                initialSharePayload = payload
            }
        }
    }

    private fun extractSharePayload(intent: Intent?): Map<String, Any?>? {
        if (intent == null) return null
        val action = intent.action ?: return null
        if (action != Intent.ACTION_SEND && action != Intent.ACTION_SEND_MULTIPLE) {
            return null
        }

        val sharedText = intent.getStringExtra(Intent.EXTRA_TEXT)
        val files = mutableListOf<Map<String, Any?>>()

        if (action == Intent.ACTION_SEND) {
            val uri = getParcelableStream(intent)
            if (uri != null) {
                copyUriToCache(uri)?.let { files.add(it) }
            }
        } else if (action == Intent.ACTION_SEND_MULTIPLE) {
            val uris = getParcelableStreamList(intent)
            for (uri in uris) {
                copyUriToCache(uri)?.let { files.add(it) }
            }
        }

        if (sharedText.isNullOrBlank() && files.isEmpty()) {
            return null
        }

        return mapOf(
            "text" to sharedText,
            "files" to files
        )
    }

    @Suppress("DEPRECATION")
    private fun getParcelableStream(intent: Intent): Uri? {
        return if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            intent.getParcelableExtra(Intent.EXTRA_STREAM, Uri::class.java)
        } else {
            intent.getParcelableExtra(Intent.EXTRA_STREAM)
        }
    }

    @Suppress("DEPRECATION")
    private fun getParcelableStreamList(intent: Intent): List<Uri> {
        return if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            intent.getParcelableArrayListExtra(Intent.EXTRA_STREAM, Uri::class.java) ?: emptyList()
        } else {
            intent.getParcelableArrayListExtra<Uri>(Intent.EXTRA_STREAM) ?: emptyList()
        }
    }

    private fun copyUriToCache(uri: Uri): Map<String, Any?>? {
        return try {
            val resolver = applicationContext.contentResolver
            val mimeType = resolver.getType(uri) ?: "application/octet-stream"
            var displayName = "shared_file"
            resolver.query(uri, arrayOf(OpenableColumns.DISPLAY_NAME), null, null, null)?.use { cursor ->
                if (cursor.moveToFirst()) {
                    val idx = cursor.getColumnIndex(OpenableColumns.DISPLAY_NAME)
                    if (idx >= 0) {
                        val name = cursor.getString(idx)
                        if (!name.isNullOrBlank()) {
                            displayName = name
                        }
                    }
                }
            }
            val safeName = displayName.replace(Regex("[^A-Za-z0-9._-]"), "_")
            val finalName = if (safeName.contains('.')) {
                safeName
            } else {
                val ext = MimeTypeMap.getSingleton().getExtensionFromMimeType(mimeType)
                if (!ext.isNullOrBlank()) "$safeName.$ext" else safeName
            }
            val shareDir = File(cacheDir, "shared_incoming").apply { mkdirs() }
            val outFile = File(shareDir, "${UUID.randomUUID()}_$finalName")
            resolver.openInputStream(uri)?.use { input ->
                FileOutputStream(outFile).use { output ->
                    input.copyTo(output)
                }
            } ?: return null
            mapOf(
                "path" to outFile.absolutePath,
                "name" to finalName,
                "mimeType" to mimeType
            )
        } catch (_: Exception) {
            null
        }
    }
}
