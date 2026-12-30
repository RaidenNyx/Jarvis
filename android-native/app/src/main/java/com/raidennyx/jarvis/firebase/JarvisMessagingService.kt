package com.raidennyx.jarvis.firebase

import com.google.firebase.messaging.FirebaseMessagingService
import com.google.firebase.messaging.RemoteMessage
import com.raidennyx.jarvis.data.SecurePrefs
import com.raidennyx.jarvis.util.NotificationHelper

/**
 * Receives background FCM push messages and stores refreshed device registration tokens.
 * Active once app/google-services.json is configured in Firebase Console.
 */
class JarvisMessagingService : FirebaseMessagingService() {

    override fun onNewToken(token: String) {
        super.onNewToken(token)
        if (token.isNotBlank()) {
            SecurePrefs(applicationContext).fcmToken = token
        }
    }

    override fun onMessageReceived(message: RemoteMessage) {
        super.onMessageReceived(message)
        val title = message.notification?.title
            ?: message.data["title"]
            ?: "J.A.R.V.I.S."
        val body = message.notification?.body
            ?: message.data["body"]
            ?: return
        NotificationHelper(applicationContext).notifyAlert(title, body)
    }
}
