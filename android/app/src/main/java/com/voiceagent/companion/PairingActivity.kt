package com.voiceagent.companion

import android.app.Activity
import android.content.Intent
import android.os.Bundle
import android.provider.Settings
import android.text.InputType
import android.view.ViewGroup.LayoutParams.MATCH_PARENT
import android.view.ViewGroup.LayoutParams.WRAP_CONTENT
import android.widget.Button
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.TextView

/** Big, simple pairing screen: server address + 6-digit code from the family dashboard. */
class PairingActivity : Activity() {
    private lateinit var status: TextView

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val pad = (24 * resources.displayMetrics.density).toInt()

        status = TextView(this).apply { textSize = 22f; text = "Not connected" }
        val server = EditText(this).apply {
            textSize = 22f
            hint = "Server, e.g. http://192.168.1.5:3000"
            inputType = InputType.TYPE_TEXT_VARIATION_URI
            setText(ServerSocket.savedServerUrl(this@PairingActivity))
        }
        val code = EditText(this).apply {
            textSize = 28f
            hint = "6-digit code"
            inputType = InputType.TYPE_CLASS_NUMBER
        }
        val connect = Button(this).apply {
            textSize = 22f
            text = "Connect"
            setOnClickListener { ServerSocket.connect(this@PairingActivity, server.text.toString(), code.text.toString()) }
        }
        val accessibility = Button(this).apply {
            textSize = 20f
            text = "Turn on Phone Sahayak in Accessibility"
            setOnClickListener { startActivity(Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS)) }
        }

        setContentView(LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(pad, pad, pad, pad)
            listOf(status, server, code, connect, accessibility).forEach {
                addView(it, LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT).apply { topMargin = pad / 2 })
            }
        })
    }

    override fun onResume() {
        super.onResume()
        ServerSocket.setStatusListener { status.text = it }
        if (AgentAccessibilityService.instance == null) status.text = "Step 1: turn on Accessibility. Step 2: connect."
    }

    override fun onPause() {
        ServerSocket.setStatusListener(null)
        super.onPause()
    }
}
