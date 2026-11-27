package com.voiceagent.companion

import android.annotation.SuppressLint
import android.content.Context
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.provider.Settings
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import org.json.JSONObject
import java.util.concurrent.TimeUnit

/**
 * Outbound WebSocket to the server (`/ws/device`, contract 7.3).
 * First connect uses the 6-digit pairing code from the dashboard; the server then issues a
 * device token that is saved and used for every reconnect.
 */
object ServerSocket {
    private const val PREFS = "voice_agent"
    private const val RECONNECT_MS = 5_000L

    private val client = OkHttpClient.Builder().pingInterval(20, TimeUnit.SECONDS).build()
    private val main = Handler(Looper.getMainLooper())
    private var socket: WebSocket? = null
    private var appContext: Context? = null
    private var listener: ((String) -> Unit)? = null

    fun setStatusListener(l: ((String) -> Unit)?) {
        listener = l
    }

    fun notifyStatus(s: String) {
        main.post { listener?.invoke(s) }
    }

    fun savedServerUrl(ctx: Context): String =
        ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE).getString("server_url", "") ?: ""

    @SuppressLint("HardwareIds")
    private fun deviceId(ctx: Context): String =
        "android-" + Settings.Secure.getString(ctx.contentResolver, Settings.Secure.ANDROID_ID)

    fun connect(ctx: Context, serverUrl: String, pairCode: String?) {
        val app = ctx.applicationContext
        appContext = app
        val prefs = app.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
        prefs.edit().putString("server_url", serverUrl).apply()
        if (!pairCode.isNullOrBlank()) prefs.edit().remove("device_token").apply()

        val wsUrl = serverUrl.trim().trimEnd('/')
            .replaceFirst(Regex("^http"), "ws") + "/ws/device"
        socket?.close(1000, "reconnecting")
        notifyStatus("Connecting to $serverUrl …")

        socket = client.newWebSocket(Request.Builder().url(wsUrl).build(), object : WebSocketListener() {
            override fun onOpen(ws: WebSocket, response: Response) {
                val hello = JSONObject()
                    .put("type", "hello")
                    .put("device_id", deviceId(app))
                    .put("model", "${Build.MANUFACTURER} ${Build.MODEL}")
                    .put("android", Build.VERSION.SDK_INT)
                val token = prefs.getString("device_token", null)
                if (token != null) hello.put("device_token", token) else hello.put("pair_token", pairCode ?: "")
                ws.send(hello.toString())
            }

            override fun onMessage(ws: WebSocket, text: String) {
                val msg = JSONObject(text)
                if (msg.optString("type") == "hello_ack") {
                    if (msg.optBoolean("ok")) {
                        prefs.edit().putString("device_token", msg.optString("device_token")).apply()
                        notifyStatus("Connected as ${msg.optString("device_id")}")
                    } else {
                        prefs.edit().remove("device_token").apply()
                        notifyStatus("Pairing failed: ${msg.optString("error")}. Get a new code from the dashboard.")
                    }
                    return
                }
                if (msg.has("cmd")) {
                    val svc = AgentAccessibilityService.instance
                    if (svc == null) {
                        ws.send(JSONObject().put("id", msg.optString("id")).put("ok", false)
                            .put("error", "accessibility service is off").toString())
                        return
                    }
                    // Accessibility actions run on the main thread.
                    main.post { svc.executor.handle(msg) { reply -> ws.send(reply.toString()) } }
                }
            }

            override fun onFailure(ws: WebSocket, t: Throwable, response: Response?) {
                notifyStatus("Disconnected: ${t.message}. Retrying…")
                scheduleReconnect()
            }

            override fun onClosed(ws: WebSocket, code: Int, reason: String) {
                if (code != 1000) {
                    notifyStatus("Closed ($code). Retrying…")
                    scheduleReconnect()
                }
            }
        })
    }

    private fun scheduleReconnect() {
        val ctx = appContext ?: return
        val prefs = ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
        if (prefs.getString("device_token", null) == null) return  // must pair again
        main.postDelayed({ connect(ctx, savedServerUrl(ctx), null) }, RECONNECT_MS)
    }
}
