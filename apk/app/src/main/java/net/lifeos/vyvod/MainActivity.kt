package net.lifeos.vyvod

import android.Manifest
import android.app.Activity
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.Color
import android.graphics.drawable.GradientDrawable
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.VibrationEffect
import android.os.Vibrator
import android.speech.RecognitionListener
import android.speech.RecognizerIntent
import android.speech.SpeechRecognizer
import android.util.Log
import android.view.Gravity
import android.view.View
import android.view.ViewGroup
import android.view.WindowInsets
import android.view.WindowInsetsController
import android.webkit.JavascriptInterface
import android.webkit.WebChromeClient
import android.webkit.WebResourceError
import android.webkit.WebResourceRequest
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.Button
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.TextView
import org.json.JSONObject

/**
 * Оболочка «Вывода»: один экран с веб-приложением + нативный микрофон + гаптика.
 * Никаких календарей, будильников, уведомлений и самообновления — этого в продукте нет.
 */
class MainActivity : Activity(), RecognitionListener {

    private lateinit var webView: WebView
    private lateinit var offline: LinearLayout
    private var recognizer: SpeechRecognizer? = null
    private var listening = false

    @Volatile private var pageTrusted = false
    private val trustedHost: String = try { Uri.parse(WidgetConfig.APP_URL).host ?: "" } catch (_: Exception) { "" }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)

        val root = FrameLayout(this)
        root.setBackgroundColor(BG)

        webView = WebView(this)
        webView.settings.apply {
            javaScriptEnabled = true
            domStorageEnabled = true
            loadWithOverviewMode = true
            useWideViewPort = true
            allowFileAccess = false
            allowContentAccess = false
            builtInZoomControls = false
            displayZoomControls = false
            mediaPlaybackRequiresUserGesture = false
        }
        webView.setBackgroundColor(BG)
        webView.overScrollMode = View.OVER_SCROLL_NEVER
        webView.isVerticalScrollBarEnabled = false
        webView.addJavascriptInterface(NativeBridge(), "NativeBridge")
        webView.webViewClient = object : WebViewClient() {
            override fun onPageStarted(view: WebView?, url: String?, favicon: android.graphics.Bitmap?) {
                pageTrusted = isTrusted(url)
                super.onPageStarted(view, url, favicon)
            }

            override fun onPageFinished(view: WebView?, url: String?) {
                pageTrusted = isTrusted(url)
                offline.visibility = View.GONE
                super.onPageFinished(view, url)
            }

            override fun shouldOverrideUrlLoading(view: WebView?, request: WebResourceRequest?): Boolean {
                val url = request?.url?.toString() ?: return false
                if (isTrusted(url)) return false
                openExternal(url)
                return true
            }

            override fun onReceivedError(view: WebView?, request: WebResourceRequest?, error: WebResourceError?) {
                if (request?.isForMainFrame == true) showOffline()
                super.onReceivedError(view, request, error)
            }
        }
        webView.webChromeClient = WebChromeClient()
        // экспорт JSON/CSV приходит с Content-Disposition: attachment — отдаём системному браузеру
        webView.setDownloadListener { url, _, _, _, _ -> openExternal(url) }

        root.addView(webView, FrameLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT))

        offline = buildOfflineView()
        offline.visibility = View.GONE
        root.addView(offline, FrameLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT))

        setContentView(root)
        setupSystemBars(root)

        webView.loadUrl(WidgetConfig.APP_URL)
    }

    /** Системные панели: тёмные, значки светлые, контент не уезжает под них. */
    private fun setupSystemBars(root: View) {
        if (Build.VERSION.SDK_INT >= 30) {
            window.setDecorFitsSystemWindows(false)
            root.setOnApplyWindowInsetsListener { v, insets ->
                val bars = insets.getInsets(WindowInsets.Type.systemBars() or WindowInsets.Type.ime())
                v.setPadding(bars.left, bars.top, bars.right, bars.bottom)
                WindowInsets.CONSUMED
            }
            window.insetsController?.setSystemBarsAppearance(
                0,
                WindowInsetsController.APPEARANCE_LIGHT_STATUS_BARS or
                    WindowInsetsController.APPEARANCE_LIGHT_NAVIGATION_BARS
            )
        } else {
            @Suppress("DEPRECATION")
            window.statusBarColor = BG
            @Suppress("DEPRECATION")
            window.navigationBarColor = BG
            @Suppress("DEPRECATION")
            window.decorView.systemUiVisibility = 0
        }
    }

    private fun buildOfflineView(): LinearLayout {
        val density = resources.displayMetrics.density
        val pad = (24 * density).toInt()
        val box = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER
            setBackgroundColor(BG)
            setPadding(pad, pad, pad, pad)
        }
        val title = TextView(this).apply {
            text = "Нет связи"
            setTextColor(INK)
            textSize = 20f
            gravity = Gravity.CENTER
        }
        val sub = TextView(this).apply {
            text = "Вывод живёт на твоём сервере. Проверь интернет и попробуй ещё раз."
            setTextColor(MUTED)
            textSize = 15f
            gravity = Gravity.CENTER
            setPadding(0, pad / 2, 0, pad)
        }
        val retry = Button(this).apply {
            text = "Повторить"
            setTextColor(BG)
            textSize = 15f
            isAllCaps = false
            minHeight = (44 * density).toInt()
            setPadding(pad, pad / 2, pad, pad / 2)
            val bg = GradientDrawable()
            bg.cornerRadius = 10 * density
            bg.setColor(ACCENT)
            background = bg
            setOnClickListener { retry() }
        }
        box.addView(title)
        box.addView(sub)
        box.addView(retry)
        return box
    }

    private fun retry() {
        offline.visibility = View.GONE
        webView.loadUrl(WidgetConfig.APP_URL)
    }

    private fun showOffline() {
        offline.visibility = View.VISIBLE
    }

    private fun isTrusted(url: String?): Boolean {
        if (url.isNullOrEmpty()) return false
        return try {
            val u = Uri.parse(url)
            u.scheme == "https" && u.host == trustedHost && (u.path ?: "").startsWith("/vyvod")
        } catch (_: Exception) {
            false
        }
    }

    private fun openExternal(url: String?) {
        if (url.isNullOrEmpty()) return
        try {
            startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(url)).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
        } catch (e: Exception) {
            Log.w(TAG, "openExternal failed", e)
        }
    }

    private fun sendJs(code: String) {
        runOnUiThread {
            try {
                webView.evaluateJavascript(code, null)
            } catch (e: Exception) {
                Log.w(TAG, "evaluateJavascript failed", e)
            }
        }
    }

    private fun voiceError(message: String) {
        sendJs("window.__vyvodVoiceError && window.__vyvodVoiceError(" + JSONObject.quote(message) + ")")
    }

    private fun vibrate(ms: Int) {
        val dur = ms.toLong().coerceIn(1L, 60L)
        try {
            val v = getSystemService(VIBRATOR_SERVICE) as Vibrator
            v.vibrate(VibrationEffect.createOneShot(dur, VibrationEffect.DEFAULT_AMPLITUDE))
        } catch (e: Exception) {
            Log.w(TAG, "haptic failed", e)
        }
    }

    // ── голос ────────────────────────────────────────────────────────────

    private fun startVoice() {
        if (listening) {
            stopVoice()
            voiceError("Запись остановлена")
            return
        }
        if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
            requestPermissions(arrayOf(Manifest.permission.RECORD_AUDIO), REQ_AUDIO)
            return
        }
        if (!SpeechRecognizer.isRecognitionAvailable(this)) {
            voiceError("Голос недоступен на этом устройстве. Напиши текстом")
            return
        }
        try {
            val sr = SpeechRecognizer.createSpeechRecognizer(this)
            recognizer = sr
            sr.setRecognitionListener(this)
            val intent = Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH).apply {
                putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
                putExtra(RecognizerIntent.EXTRA_LANGUAGE, "ru-RU")
                putExtra(RecognizerIntent.EXTRA_LANGUAGE_PREFERENCE, "ru-RU")
                putExtra(RecognizerIntent.EXTRA_PARTIAL_RESULTS, false)
                putExtra(RecognizerIntent.EXTRA_MAX_RESULTS, 1)
                putExtra(RecognizerIntent.EXTRA_SPEECH_INPUT_COMPLETE_SILENCE_LENGTH_MILLIS, 1500L)
                putExtra(RecognizerIntent.EXTRA_SPEECH_INPUT_POSSIBLY_COMPLETE_SILENCE_LENGTH_MILLIS, 1500L)
            }
            listening = true
            sr.startListening(intent)
        } catch (e: Exception) {
            Log.w(TAG, "startListening failed", e)
            listening = false
            destroyRecognizer()
            voiceError("Не получилось включить микрофон. Напиши текстом")
        }
    }

    private fun stopVoice() {
        listening = false
        destroyRecognizer()
    }

    private fun destroyRecognizer() {
        val sr = recognizer
        recognizer = null
        if (sr != null) {
            try { sr.stopListening() } catch (_: Exception) {}
            try { sr.cancel() } catch (_: Exception) {}
            try { sr.destroy() } catch (_: Exception) {}
        }
    }

    override fun onRequestPermissionsResult(
        requestCode: Int,
        permissions: Array<out String>,
        grantResults: IntArray
    ) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults)
        if (requestCode != REQ_AUDIO) return
        if (grantResults.isNotEmpty() && grantResults[0] == PackageManager.PERMISSION_GRANTED) {
            startVoice()
        } else {
            voiceError("Нужен доступ к микрофону. Напиши текстом")
        }
    }

    override fun onReadyForSpeech(params: Bundle?) {}
    override fun onBeginningOfSpeech() {}
    override fun onRmsChanged(rmsdB: Float) {}
    override fun onBufferReceived(buffer: ByteArray?) {}
    override fun onEndOfSpeech() {}
    override fun onPartialResults(partialResults: Bundle?) {}
    override fun onEvent(eventType: Int, params: Bundle?) {}

    override fun onResults(results: Bundle?) {
        val text = results
            ?.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION)
            ?.firstOrNull()
            ?.trim()
            .orEmpty()
        stopVoice()
        if (text.isEmpty()) {
            voiceError("Не расслышал. Напиши текстом")
        } else {
            sendJs("window.__vyvodVoice && window.__vyvodVoice(" + JSONObject.quote(text) + ")")
        }
    }

    override fun onError(error: Int) {
        stopVoice()
        val message = when (error) {
            SpeechRecognizer.ERROR_INSUFFICIENT_PERMISSIONS -> "Нужен доступ к микрофону. Напиши текстом"
            SpeechRecognizer.ERROR_NETWORK, SpeechRecognizer.ERROR_NETWORK_TIMEOUT ->
                "Распознавание без сети не работает. Напиши текстом"
            else -> "Не расслышал. Напиши текстом"
        }
        voiceError(message)
    }

    // ── мост JS → native ─────────────────────────────────────────────────

    private inner class NativeBridge {
        @JavascriptInterface
        fun voiceStart() {
            if (!pageTrusted) return
            runOnUiThread { startVoice() }
        }

        @JavascriptInterface
        fun haptic(ms: Int) {
            if (!pageTrusted) return
            runOnUiThread { vibrate(ms) }
        }
    }

    @Suppress("DEPRECATION")
    override fun onBackPressed() {
        if (offline.visibility == View.VISIBLE) {
            retry()
            return
        }
        if (webView.canGoBack()) {
            webView.goBack()
            return
        }
        super.onBackPressed()
    }

    override fun onPause() {
        if (listening) {
            stopVoice()
            voiceError("Запись остановлена")
        }
        super.onPause()
    }

    override fun onDestroy() {
        stopVoice()
        super.onDestroy()
    }

    companion object {
        private const val TAG = "Vyvod"
        private const val REQ_AUDIO = 51
        private val BG = Color.parseColor("#111110")
        private val INK = Color.parseColor("#F4F1EA")
        private val MUTED = Color.parseColor("#A9A49A")
        private val ACCENT = Color.parseColor("#E0A94F")
    }
}
