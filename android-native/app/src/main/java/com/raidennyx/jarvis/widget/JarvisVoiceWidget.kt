package com.raidennyx.jarvis.widget

import android.app.PendingIntent
import android.appwidget.AppWidgetManager
import android.appwidget.AppWidgetProvider
import android.content.Context
import android.content.Intent
import android.widget.RemoteViews
import com.raidennyx.jarvis.MainActivity
import com.raidennyx.jarvis.R

/**
 * Home-screen quick launcher widget for J.A.R.V.I.S. with one-tap access to
 * voice input, daily briefing, and the Lyria 4 Music Studio.
 */
class JarvisVoiceWidget : AppWidgetProvider() {

    override fun onUpdate(context: Context, appWidgetManager: AppWidgetManager, appWidgetIds: IntArray) {
        for (appWidgetId in appWidgetIds) {
            val views = RemoteViews(context.packageName, R.layout.jarvis_voice_widget)
            views.setOnClickPendingIntent(
                R.id.widget_root,
                actionIntent(context, 1, Intent.ACTION_MAIN)
            )
            views.setOnClickPendingIntent(
                R.id.widget_btn_speak,
                actionIntent(context, 2, ACTION_LISTEN)
            )
            views.setOnClickPendingIntent(
                R.id.widget_btn_briefing,
                actionIntent(context, 3, ACTION_BRIEFING)
            )
            views.setOnClickPendingIntent(
                R.id.widget_btn_studio,
                actionIntent(context, 4, ACTION_STUDIO)
            )
            appWidgetManager.updateAppWidget(appWidgetId, views)
        }
    }

    private fun actionIntent(context: Context, reqCode: Int, action: String): PendingIntent {
        val intent = Intent(context, MainActivity::class.java).apply {
            this.action = action
            flags = Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_SINGLE_TOP or Intent.FLAG_ACTIVITY_CLEAR_TOP
        }
        return PendingIntent.getActivity(
            context,
            reqCode,
            intent,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        )
    }

    companion object {
        const val ACTION_LISTEN = "com.raidennyx.jarvis.ACTION_LISTEN"
        const val ACTION_BRIEFING = "com.raidennyx.jarvis.ACTION_BRIEFING"
        const val ACTION_STUDIO = "com.raidennyx.jarvis.ACTION_STUDIO"
    }
}
