package com.voiceagent.companion

import android.accessibilityservice.AccessibilityService
import android.graphics.Rect
import android.view.accessibility.AccessibilityNodeInfo
import org.json.JSONArray
import org.json.JSONObject

/**
 * Walks the active window and produces Screen JSON (requirements.md contract 7.2).
 * Element ids ("n0", "n1", ...) are valid until the next dump; tap/type use them.
 */
class ScreenReader {
    private val nodes = HashMap<String, AccessibilityNodeInfo>()

    @Synchronized
    fun node(id: String): AccessibilityNodeInfo? = nodes[id]

    @Synchronized
    fun dump(service: AccessibilityService): JSONObject {
        nodes.clear()
        val root = service.rootInActiveWindow
        val elements = JSONArray()
        if (root != null) walk(root, elements)
        val dm = service.resources.displayMetrics
        return JSONObject()
            .put("package", root?.packageName?.toString() ?: "")
            .put("activity", "")
            .put("width", dm.widthPixels)
            .put("height", dm.heightPixels)
            .put("elements", elements)
    }

    /** First scrollable node of the last dump (used by scroll). */
    @Synchronized
    fun firstScrollable(): AccessibilityNodeInfo? = nodes.values.firstOrNull { it.isScrollable }

    private fun walk(n: AccessibilityNodeInfo, out: JSONArray) {
        if (!n.isVisibleToUser) return
        val text = n.text?.toString() ?: ""
        val desc = n.contentDescription?.toString() ?: ""
        val keep = text.isNotEmpty() || desc.isNotEmpty() || n.isClickable || n.isScrollable || n.isEditable
        if (keep) {
            val id = "n${out.length()}"
            nodes[id] = n
            val r = Rect()
            n.getBoundsInScreen(r)
            out.put(
                JSONObject()
                    .put("id", id)
                    .put("text", text)
                    .put("desc", desc)
                    .put("resource_id", n.viewIdResourceName ?: "")
                    .put("cls", n.className?.toString()?.substringAfterLast('.') ?: "")
                    .put("bounds", JSONArray(listOf(r.left, r.top, r.right, r.bottom)))
                    .put("clickable", n.isClickable)
                    .put("editable", n.isEditable)
                    .put("scrollable", n.isScrollable)
                    .put("password", n.isPassword)
            )
        }
        for (i in 0 until n.childCount) {
            n.getChild(i)?.let { walk(it, out) }
        }
    }
}
