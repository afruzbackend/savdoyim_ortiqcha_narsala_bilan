package uz.savdoyim.app

import android.Manifest
import android.app.Activity
import android.app.DownloadManager
import android.content.ActivityNotFoundException
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.os.Environment
import android.provider.MediaStore
import android.webkit.CookieManager
import android.webkit.WebSettings
import androidx.core.content.FileProvider
import io.flutter.embedding.android.FlutterActivity
import io.flutter.embedding.engine.FlutterEngine
import io.flutter.plugin.common.MethodChannel
import java.io.File

/**
 * Sayt WebView ichida ishlashi uchun kerak bo'lgan qurilma imkoniyatlari (qo'shimcha paketsiz):
 *  - ruxsat     — kamera (barkod skaner) va joylashuv (haydovchi kuzatuvi) uchun Android ruxsati
 *  - faylTanla  — <input type="file"> (rasm, Excel/CSV, PDF); rasm bo'lsa kameradan olish ham
 *  - tashqiOch  — tel:, xarita, Telegram va boshqa tashqi havolalarni tegishli ilovada ochish
 *  - yuklabOl   — sayt fayli (hisobot PDF/Excel, CSV) WebView sessiyasi (cookie) bilan "Yuklanmalar"ga
 */
class MainActivity : FlutterActivity() {
    private val kanal = "uz.savdoyim.app/tizim"
    private val ruxsatKodi = 701
    private val faylKodi = 702

    private var ruxsatNatija: MethodChannel.Result? = null
    private var faylNatija: MethodChannel.Result? = null
    private var kameraUri: Uri? = null

    override fun configureFlutterEngine(flutterEngine: FlutterEngine) {
        super.configureFlutterEngine(flutterEngine)
        MethodChannel(flutterEngine.dartExecutor.binaryMessenger, kanal).setMethodCallHandler { call, result ->
            when (call.method) {
                "ruxsat" -> ruxsatSora(call.argument<List<String>>("turlar") ?: emptyList(), result)
                "faylTanla" -> faylTanla(
                    call.argument<List<String>>("turlar") ?: emptyList(),
                    call.argument<Boolean>("kop") ?: false,
                    call.argument<Boolean>("kamera") ?: false,
                    result,
                )
                "tashqiOch" -> result.success(tashqiOch(call.argument<String>("url") ?: ""))
                "yuklabOl" -> result.success(yuklabOl(call.argument<String>("url") ?: "", call.argument<String>("nom") ?: ""))
                else -> result.notImplemented()
            }
        }
    }

    // ── Ruxsatlar ──
    private fun ruxsatSora(turlar: List<String>, result: MethodChannel.Result) {
        val kerak = turlar.flatMap {
            when (it) {
                "kamera" -> listOf(Manifest.permission.CAMERA)
                "joylashuv" -> listOf(Manifest.permission.ACCESS_FINE_LOCATION, Manifest.permission.ACCESS_COARSE_LOCATION)
                else -> emptyList()
            }
        }.filter { checkSelfPermission(it) != PackageManager.PERMISSION_GRANTED }
        if (kerak.isEmpty()) { result.success(true); return }
        if (ruxsatNatija != null) { result.success(false); return }
        ruxsatNatija = result
        requestPermissions(kerak.toTypedArray(), ruxsatKodi)
    }

    override fun onRequestPermissionsResult(requestCode: Int, permissions: Array<out String>, grantResults: IntArray) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults)
        if (requestCode != ruxsatKodi) return
        // Joylashuvda taxminiy (coarse) ruxsat ham yetadi — kamida bittasi berilgan bo'lsa yetarli
        val berildi = grantResults.isNotEmpty() && grantResults.any { it == PackageManager.PERMISSION_GRANTED }
        ruxsatNatija?.success(berildi)
        ruxsatNatija = null
    }

    // ── Fayl tanlash ──
    private fun faylTanla(turlar: List<String>, kop: Boolean, kamera: Boolean, result: MethodChannel.Result) {
        faylNatija?.success(emptyList<String>())     // oldingi ochiq qolgan so'rov — bo'sh javob
        faylNatija = result
        kameraUri = null

        // accept="image/*" kabi MIME turlari bo'lsa — o'shalar; ".xlsx" kabi kengaytma bo'lsa — hamma fayl
        // (to'g'ri kengaytmani sayt o'zi tekshiradi; Android fayl menejerlari CSV/XLSX turini ko'pincha noto'g'ri beradi)
        val mimelar = turlar.map { it.trim() }.filter { it.isNotEmpty() }
        val faqatMime = mimelar.isNotEmpty() && mimelar.all { it.contains('/') }
        val tanlash = Intent(Intent.ACTION_GET_CONTENT).apply {
            addCategory(Intent.CATEGORY_OPENABLE)
            type = if (faqatMime && mimelar.size == 1) mimelar[0] else "*/*"
            if (faqatMime && mimelar.size > 1) putExtra(Intent.EXTRA_MIME_TYPES, mimelar.toTypedArray())
            putExtra(Intent.EXTRA_ALLOW_MULTIPLE, kop)
        }

        val rasmMumkin = mimelar.isEmpty() || mimelar.any { it.startsWith("image/") }
        val qoshimcha = mutableListOf<Intent>()
        if (rasmMumkin && checkSelfPermission(Manifest.permission.CAMERA) == PackageManager.PERMISSION_GRANTED) {
            try {
                val papka = File(cacheDir, "kamera").apply { mkdirs() }
                val fayl = File.createTempFile("rasm_", ".jpg", papka)
                val uri = FileProvider.getUriForFile(this, "$packageName.fayllar", fayl)
                kameraUri = uri
                qoshimcha += Intent(MediaStore.ACTION_IMAGE_CAPTURE).apply {
                    putExtra(MediaStore.EXTRA_OUTPUT, uri)
                    addFlags(Intent.FLAG_GRANT_WRITE_URI_PERMISSION or Intent.FLAG_GRANT_READ_URI_PERMISSION)
                }
            } catch (_: Exception) { kameraUri = null }
        }

        val niyat = if (kamera && qoshimcha.isNotEmpty()) qoshimcha[0]
        else Intent.createChooser(tanlash, "Faylni tanlang").apply {
            if (qoshimcha.isNotEmpty()) putExtra(Intent.EXTRA_INITIAL_INTENTS, qoshimcha.toTypedArray())
        }
        try {
            startActivityForResult(niyat, faylKodi)
        } catch (_: ActivityNotFoundException) {
            faylNatija?.success(emptyList<String>())
            faylNatija = null
        }
    }

    @Deprecated("FlutterActivity hali ham shu usul orqali natija beradi")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        super.onActivityResult(requestCode, resultCode, data)
        if (requestCode != faylKodi) return
        val natija = faylNatija ?: return
        faylNatija = null
        if (resultCode != Activity.RESULT_OK) { natija.success(emptyList<String>()); return }

        val urilar = mutableListOf<String>()
        val clip = data?.clipData
        if (clip != null) for (i in 0 until clip.itemCount) urilar += clip.getItemAt(i).uri.toString()
        else data?.data?.let { urilar += it.toString() }
        // Kamera rasmi: intent bo'sh qaytadi, rasm bizning faylimizga yozilgan bo'ladi
        if (urilar.isEmpty()) kameraUri?.let { urilar += it.toString() }
        natija.success(urilar)
    }

    // ── Fayl yuklab olish (WebView'dagi login sessiyasi bilan) ──
    private fun yuklabOl(url: String, nom: String): Boolean {
        return try {
            val uri = Uri.parse(url)
            if (uri.scheme != "https" && uri.scheme != "http") return false
            val fayl = nom.replace(Regex("[^A-Za-z0-9._-]"), "_").ifBlank { "savdoyim_fayl" }
            val sorov = DownloadManager.Request(uri).apply {
                CookieManager.getInstance().getCookie(url)?.let { addRequestHeader("Cookie", it) }
                addRequestHeader("User-Agent", WebSettings.getDefaultUserAgent(this@MainActivity))
                setTitle(fayl)
                setNotificationVisibility(DownloadManager.Request.VISIBILITY_VISIBLE_NOTIFY_COMPLETED)
                // Android 10+ — umumiy "Download" papkasi ruxsatsiz; eskisida — ilovaning o'z papkasi
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
                    setDestinationInExternalPublicDir(Environment.DIRECTORY_DOWNLOADS, fayl)
                } else {
                    setDestinationInExternalFilesDir(this@MainActivity, Environment.DIRECTORY_DOWNLOADS, fayl)
                }
            }
            (getSystemService(DOWNLOAD_SERVICE) as DownloadManager).enqueue(sorov)
            true
        } catch (_: Exception) {
            false
        }
    }

    // ── Tashqi havolalar ──
    private fun tashqiOch(url: String): Boolean {
        if (url.isBlank()) return false
        return try {
            startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(url)).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
            true
        } catch (_: Exception) {
            false
        }
    }
}
