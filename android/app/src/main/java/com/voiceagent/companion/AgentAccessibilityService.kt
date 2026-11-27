package com.voiceagent.companion

import android.accessibilityservice.AccessibilityService
import android.view.accessibility.AccessibilityEvent

/** Reads the screen and performs actions for the agent. Turned on by the user in Accessibility settings. */
class AgentAccessibilityService : AccessibilityService() {

    companion object {
        @Volatile
        var instance: AgentAccessibilityService? = null
            private set
    }

    val reader = ScreenReader()
    val executor by lazy { CommandExecutor(this) }

    override fun onServiceConnected() {
        super.onServiceConnected()
        instance = this
        ServerSocket.notifyStatus("Accessibility on")
    }

    override fun onAccessibilityEvent(event: AccessibilityEvent?) {
        // Phase 1: screen is read on demand (get_screen). Event streaming comes later if needed.
    }

    override fun onInterrupt() {}

    override fun onDestroy() {
        instance = null
        super.onDestroy()
    }
}
