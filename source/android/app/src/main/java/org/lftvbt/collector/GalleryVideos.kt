package org.lftvbt.collector

import android.content.ContentResolver
import android.content.ContentUris
import android.content.ContentValues
import android.content.Context
import android.net.Uri
import android.os.Bundle
import android.os.ParcelFileDescriptor
import android.provider.BaseColumns
import android.provider.MediaStore
import androidx.compose.runtime.mutableStateOf
import androidx.core.content.ContextCompat
import org.json.JSONObject
import java.io.InputStream
import java.security.MessageDigest
import java.time.Instant
import java.util.concurrent.Executors

internal object GalleryVideoMetadata {
    const val ALBUM = "DCIM/LFTVBT/"
    fun name(prefix: String): String {
        require(prefix.matches(Regex("[A-Za-z0-9_-]{1,100}")))
        return "LFTVBT-$prefix.mp4"
    }
    // Historical clips lack wall-clock callbacks; use the UTC capture ID, not export time.
    fun dateTaken(prefix: String, report: JSONObject): Long {
        for (key in listOf("video_start_event_epoch_ms", "video_start_requested_epoch_ms")) {
            val value = report.optLong(key, -1)
            if (value > 0) return value
        }
        val m = Regex("^v4-(\\d{4}-\\d{2}-\\d{2}T\\d{2})-(\\d{2})-(\\d{2})(?:-(\\d{1,9}))?Z-[0-9a-fA-F]{8}$").matchEntire(prefix)
            ?: error("Original recording date unavailable")
        val fraction = m.groupValues[4].let { if (it.isEmpty()) "" else ".$it" }
        return Instant.parse(m.groupValues[1] + ":" + m.groupValues[2] + ":" +
            m.groupValues[3] + fraction + "Z").toEpochMilli()
    }
    fun sha256(stream: InputStream): String {
        val hash = MessageDigest.getInstance("SHA-256")
        val buffer = ByteArray(64 * 1024)
        while (true) {
            val n = stream.read(buffer)
            if (n < 0) break
            if (n > 0) hash.update(buffer, 0, n)
        }
        return hash.digest().joinToString("") { "%02x".format(it.toInt() and 0xff) }
    }
}

/** A local, independently retryable gallery copy; never owns the original or raw capture. */
internal object GalleryVideos {
    private const val PREFS = "gallery-video-v1"
    private const val AUTO = "auto_save"
    private val writer = Executors.newSingleThreadExecutor()
    private val inFlight = mutableSetOf<String>() // Main thread only.
    private val changes = mutableStateOf(0)
    private fun prefs(context: Context) = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
    fun autoEnabled(context: Context) = prefs(context).getBoolean(AUTO, true)
    fun setAutoEnabled(context: Context, enabled: Boolean) {
        prefs(context).edit().putBoolean(AUTO, enabled).apply()
    }
    private fun receipt(context: Context, prefix: String): JSONObject =
        runCatching { JSONObject(prefs(context).getString("receipt:$prefix", "{}") ?: "{}") }.getOrDefault(JSONObject())
    private fun saveReceipt(context: Context, prefix: String, value: JSONObject) {
        check(prefs(context).edit().putString("receipt:$prefix", value.toString()).commit()) { "Gallery receipt could not be saved" }
    }
    fun status(context: Context, prefix: String): String {
        changes.value
        if (prefix in inFlight) return "Saving to gallery…"
        val r = receipt(context, prefix)
        return when (r.optString("status")) {
            "PUBLISHED" -> "Saved to Gallery · LFTVBT"
            "ERROR" -> "Gallery save failed · " + r.optString("error", "Try again")
            "PENDING" -> "Gallery save interrupted · retry"
            else -> "Not saved to gallery"
        }
    }
    fun busy(prefix: String): Boolean { changes.value; return prefix in inFlight }

    private data class Row(val uri: Uri, val name: String, val path: String, val owner: String?,
                           val pending: Boolean, val date: Long)
    private val projection = arrayOf(BaseColumns._ID, MediaStore.MediaColumns.DISPLAY_NAME,
        MediaStore.MediaColumns.RELATIVE_PATH, MediaStore.MediaColumns.OWNER_PACKAGE_NAME,
        MediaStore.MediaColumns.IS_PENDING, MediaStore.MediaColumns.DATE_TAKEN)
    private fun rows(resolver: ContentResolver, collection: Uri, uri: Uri, name: String? = null): List<Row> {
        val args = Bundle().apply {
            putInt(MediaStore.QUERY_ARG_MATCH_PENDING, MediaStore.MATCH_INCLUDE)
            if (name != null) {
                putString(ContentResolver.QUERY_ARG_SQL_SELECTION,
                    MediaStore.MediaColumns.DISPLAY_NAME + " = ? AND " + MediaStore.MediaColumns.RELATIVE_PATH + " = ?")
                putStringArray(ContentResolver.QUERY_ARG_SQL_SELECTION_ARGS, arrayOf(name, GalleryVideoMetadata.ALBUM))
            }
        }
        return resolver.query(uri, projection, args, null)?.use { cursor ->
            buildList {
                while (cursor.moveToNext()) add(Row(ContentUris.withAppendedId(collection, cursor.getLong(0)),
                    cursor.getString(1), cursor.getString(2), cursor.getString(3),
                    cursor.getInt(4) != 0, cursor.getLong(5)))
            }
        } ?: error("Gallery could not be queried")
    }
    private fun hashAt(resolver: ContentResolver, uri: Uri): String =
        (resolver.openInputStream(uri) ?: error("Gallery copy unreadable")).use(GalleryVideoMetadata::sha256)

    /** Serialize work off the capture thread; repeated saves of a valid copy are no-ops. */
    fun publish(context: Context, prefix: String, complete: (Boolean) -> Unit = {}) {
        val name = GalleryVideoMetadata.name(prefix)
        if (!inFlight.add(prefix)) return
        changes.value++
        val app = context.applicationContext
        writer.execute {
            val resolver = app.contentResolver
            val collection = MediaStore.Video.Media.getContentUri(MediaStore.VOLUME_EXTERNAL_PRIMARY)
            var uri: Uri? = null
            var ownedPending = false
            val success = runCatching {
                val report = SetVideos.read(app, prefix) ?: error("Missing video report")
                require(report.optString("integrity") == "SAVED" && !report.has("persistence_error")) { "Video is incomplete" }
                val source = SetVideos.clip(app, prefix)
                require(source.isFile && source.length() > 0 && report.optLong("bytes", -1) == source.length() &&
                    report.optLong("duration_ms", -1) > 0) { "Original video not verified" }
                val expectedHash = source.inputStream().use(GalleryVideoMetadata::sha256)
                val date = GalleryVideoMetadata.dateTaken(prefix, report)
                val known = receipt(app, prefix).optString("uri").takeIf { it.isNotBlank() }?.let(Uri::parse)
                // Reconcile prior URI even if renamed, then stable name. Never overwrite public media.
                val existing = known?.let { rows(resolver, collection, it).singleOrNull() }
                    ?: rows(resolver, collection, collection, name).let {
                        require(it.size <= 1) { "Multiple gallery matches; no duplicate created" }
                        it.singleOrNull()
                    }
                if (existing != null) {
                    require(existing.owner == app.packageName) { "Gallery name belongs to another app" }
                    uri = existing.uri
                    ownedPending = existing.pending
                    if (!existing.pending) {
                        require(hashAt(resolver, existing.uri) == expectedHash) { "Existing gallery copy differs; original retained" }
                        saveReceipt(app, prefix, JSONObject().put("status", "PUBLISHED")
                            .put("uri", existing.uri.toString()).put("sha256", expectedHash)
                            .put("requested_date_taken_epoch_ms", date).put("gallery_date_taken_epoch_ms", existing.date))
                        return@runCatching
                    }
                } else {
                    val values = ContentValues().apply {
                        put(MediaStore.MediaColumns.DISPLAY_NAME, name)
                        put(MediaStore.MediaColumns.MIME_TYPE, "video/mp4")
                        put(MediaStore.MediaColumns.RELATIVE_PATH, GalleryVideoMetadata.ALBUM)
                        put(MediaStore.MediaColumns.DATE_TAKEN, date)
                        put(MediaStore.MediaColumns.IS_PENDING, 1)
                    }
                    uri = resolver.insert(collection, values) ?: error("Gallery insert failed")
                    ownedPending = true
                }
                val destination = checkNotNull(uri)
                saveReceipt(app, prefix, JSONObject().put("status", "PENDING").put("uri", destination.toString()))
                val row = rows(resolver, collection, destination).single()
                require(row.owner == app.packageName && row.pending && row.name == name && row.path == GalleryVideoMetadata.ALBUM) {
                    "Gallery filename or ownership changed"
                }
                val fd = resolver.openFileDescriptor(destination, "rwt") ?: error("Gallery file unavailable")
                ParcelFileDescriptor.AutoCloseOutputStream(fd).use { out ->
                    source.inputStream().use { it.copyTo(out, 64 * 1024) }
                    out.fd.sync()
                }
                require(hashAt(resolver, destination) == expectedHash) { "Gallery copy verification failed" }
                val published = ContentValues().apply {
                    put(MediaStore.MediaColumns.IS_PENDING, 0)
                    put(MediaStore.MediaColumns.DATE_TAKEN, date)
                }
                require(resolver.update(destination, published, null, null) == 1) { "Gallery publication failed" }
                ownedPending = false
                val actual = rows(resolver, collection, destination).single()
                require(!actual.pending && actual.owner == app.packageName) { "Gallery publication not confirmed" }
                saveReceipt(app, prefix, JSONObject().put("status", "PUBLISHED").put("uri", destination.toString())
                    .put("sha256", expectedHash).put("requested_date_taken_epoch_ms", date)
                    .put("gallery_date_taken_epoch_ms", actual.date))
            }.onFailure { error ->
                // Reconcile after a possible provider-side success. Only delete an owned unpublished row.
                if (ownedPending && uri != null) runCatching {
                    val candidate = rows(resolver, collection, checkNotNull(uri)).singleOrNull()
                    if (candidate?.pending == true && candidate.owner == app.packageName)
                        resolver.delete(candidate.uri, null, null)
                }
                runCatching {
                    saveReceipt(app, prefix, JSONObject().put("status", "ERROR")
                        .put("uri", uri?.toString() ?: receipt(app, prefix).optString("uri"))
                        .put("error", error.message ?: "Unknown error"))
                }
            }.isSuccess
            ContextCompat.getMainExecutor(app).execute {
                inFlight.remove(prefix); changes.value++; complete(success)
            }
        }
    }
}
