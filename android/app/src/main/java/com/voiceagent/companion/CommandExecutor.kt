package com.voiceagent.companion

import android.accessibilityservice.AccessibilityService
import android.accessibilityservice.GestureDescription
import android.content.Intent
import android.graphics.Bitmap
import android.graphics.Path
import android.graphics.Rect
import android.os.Build
import android.os.Bundle
import android.util.Base64
import android.view.Display
import android.view.accessibility.AccessibilityNodeInfo
import org.json.JSONObject
import java.io.ByteArrayOutputStream

/** Runs one server command (contract 7.3) and replies {"id", "ok", ...}. */
class CommandExecutor(private val svc: AgentAccessibilityService) {

    fun handle(cmd: JSONObject, reply: (JSONObject) -> Unit) {
        val id = cmd.optString("id")
        val ok = { extra: JSONObject -> reply(extra.put("id", id).put("ok", true)) }
        val fail = { msg: String -> reply(JSONObject().put("id", id).put("ok", false).put("error", msg)) }
        try {
            when (cmd.optString("cmd")) {
                "get_screen" -> ok(JSONObject().put("screen", svc.reader.dump(svc)))
                "tap" -> if (cmd.has("x")) {
                    gestureTap(cmd.getInt("x").toFloat(), cmd.getInt("y").toFloat(), ok, fail)
                } else {
                    tapNode(cmd.getString("target"), ok, fail)
                }
                "type" -> typeText(cmd.getString("text"), cmd.optString("target", ""), ok, fail)
                "screenshot" -> screenshot(ok, fail)
                "open_app" -> openApp(cmd.optString("name", cmd.optString("package")), ok, fail)
                "scroll" -> scroll(cmd.optString("direction", "down"), ok, fail)
                "back" -> global(AccessibilityService.GLOBAL_ACTION_BACK, ok, fail)
                "home" -> global(AccessibilityService.GLOBAL_ACTION_HOME, ok, fail)
                else -> fail("unknown cmd ${cmd.optString("cmd")}")
            }
        } catch (e: Exception) {
            fail(e.message ?: e.toString())
        }
    }

    private fun tapNode(target: String, ok: (JSONObject) -> Unit, fail: (String) -> Unit) {
        val node = svc.reader.node(target) ?: return fail("element $target not in last screen; call get_screen")
        var n: AccessibilityNodeInfo? = node
        while (n != null && !n.isClickable) n = n.parent
        if (n != null && n.performAction(AccessibilityNodeInfo.ACTION_CLICK)) return ok(JSONObject())
        val r = Rect()
        node.getBoundsInScreen(r)
        gestureTap(r.exactCenterX(), r.exactCenterY(), ok, fail)
    }

    private fun gestureTap(x: Float, y: Float, ok: (JSONObject) -> Unit, fail: (String) -> Unit) {
        val path = Path().apply { moveTo(x, y) }
        val gesture = GestureDescription.Builder()
            .addStroke(GestureDescription.StrokeDescription(path, 0, 60))
            .build()
        val dispatched = svc.dispatchGesture(gesture, object : AccessibilityService.GestureResultCallback() {
            override fun onCompleted(g: GestureDescription?) = ok(JSONObject())
            override fun onCancelled(g: GestureDescription?) = fail("tap gesture cancelled")
        }, null)
        if (!dispatched) fail("tap gesture not dispatched")
    }

    private fun typeText(text: String, target: String, ok: (JSONObject) -> Unit, fail: (String) -> Unit) {
        val node = if (target.isNotEmpty()) svc.reader.node(target)
        else svc.rootInActiveWindow?.findFocus(AccessibilityNodeInfo.FOCUS_INPUT)
        if (node == null) return fail("no text field to type into")
        // Safety: the agent never types into password or PIN fields.
        if (node.isPassword) return fail("refusing to type into a password/PIN field")
        val args = Bundle().apply {
            putCharSequence(AccessibilityNodeInfo.ACTION_ARGUMENT_SET_TEXT_CHARSEQUENCE, text)
        }
        if (node.performAction(AccessibilityNodeInfo.ACTION_SET_TEXT, args)) ok(JSONObject())
        else fail("set text failed")
    }

    private fun screenshot(ok: (JSONObject) -> Unit, fail: (String) -> Unit) {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.R) return fail("screenshot needs Android 11+")
        svc.takeScreenshot(Display.DEFAULT_DISPLAY, svc.mainExecutor,
            object : AccessibilityService.TakeScreenshotCallback {
                override fun onSuccess(result: AccessibilityService.ScreenshotResult) {
                    val hw = Bitmap.wrapHardwareBuffer(result.hardwareBuffer, result.colorSpace)
                    result.hardwareBuffer.close()
                    if (hw == null) return fail("could not read screenshot buffer")
                    val bmp = hw.copy(Bitmap.Config.ARGB_8888, false)
                    hw.recycle()
                    val bytes = ByteArrayOutputStream().use { out ->
                        bmp.compress(Bitmap.CompressFormat.PNG, 100, out)
                        out.toByteArray()
                    }
                    bmp.recycle()
                    ok(JSONObject().put("png_b64", Base64.encodeToString(bytes, Base64.NO_WRAP)))
                }

                override fun onFailure(errorCode: Int) = fail("screenshot failed (code $errorCode)")
            })
    }

    private fun openApp(nameOrPackage: String, ok: (JSONObject) -> Unit, fail: (String) -> Unit) {
        val pm = svc.packageManager
        val found: Intent? = if ('.' in nameOrPackage && ' ' !in nameOrPackage) {
            pm.getLaunchIntentForPackage(nameOrPackage)
        } else {
            val launcher = Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_LAUNCHER)
            val apps = pm.queryIntentActivities(launcher, 0)
            val wanted = nameOrPackage.trim().lowercase()
            val match = apps.firstOrNull { it.loadLabel(pm).toString().lowercase() == wanted }
                ?: apps.firstOrNull { it.loadLabel(pm).toString().lowercase().contains(wanted) }
            match?.let { pm.getLaunchIntentForPackage(it.activityInfo.packageName) }
        }
        val intent = found ?: return fail("app '$nameOrPackage' not found")
        intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        svc.startActivity(intent)
        ok(JSONObject())
    }

    private fun scroll(direction: String, ok: (JSONObject) -> Unit, fail: (String) -> Unit) {
        val node = svc.reader.firstScrollable() ?: return fail("nothing scrollable on the last screen")
        val action = if (direction == "up" || direction == "left") AccessibilityNodeInfo.ACTION_SCROLL_BACKWARD
        else AccessibilityNodeInfo.ACTION_SCROLL_FORWARD
        if (node.performAction(action)) ok(JSONObject()) else fail("scroll failed")
    }

    private fun global(action: Int, ok: (JSONObject) -> Unit, fail: (String) -> Unit) {
        if (svc.performGlobalAction(action)) ok(JSONObject()) else fail("global action failed")
    }
}
