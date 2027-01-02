package com.raidennyx.jarvis.firebase

import android.annotation.SuppressLint
import android.content.Context
import android.content.Intent
import com.google.android.gms.auth.api.signin.GoogleSignIn
import com.google.android.gms.auth.api.signin.GoogleSignInClient
import com.google.android.gms.auth.api.signin.GoogleSignInOptions
import com.google.android.gms.common.api.ApiException
import com.google.firebase.FirebaseApp
import com.google.firebase.auth.FirebaseAuth
import com.google.firebase.auth.GoogleAuthProvider
import com.google.firebase.firestore.FirebaseFirestore
import com.google.firebase.firestore.ListenerRegistration
import com.google.firebase.messaging.FirebaseMessaging
import com.raidennyx.jarvis.BuildConfig
import com.raidennyx.jarvis.data.MemoryItem
import com.raidennyx.jarvis.data.NoteItem
import com.raidennyx.jarvis.data.ReminderItem
import com.raidennyx.jarvis.data.SecurePrefs
import java.time.Instant

data class FirebaseUserSummary(
    val uid: String = "",
    val email: String = "",
    val displayName: String = ""
)

/**
 * Real Firebase Auth (Google Sign-In), named Firestore ('jarvis-db') sync,
 * and FCM registration wrapper. Gracefully stays inactive until
 * app/google-services.json is provided and rebuilt.
 */
class CloudFirebaseManager(
    private val context: Context,
    private val prefs: SecurePrefs,
    private val onUserChanged: (FirebaseUserSummary?) -> Unit,
    private val onMemories: (List<MemoryItem>) -> Unit,
    private val onNotes: (List<NoteItem>) -> Unit,
    private val onReminders: (List<ReminderItem>) -> Unit,
    private val onFcmToken: (String) -> Unit,
    private val onError: (String) -> Unit
) {
    private var auth: FirebaseAuth? = null
    private var db: FirebaseFirestore? = null
    private var signInClient: GoogleSignInClient? = null
    private val listeners = mutableListOf<ListenerRegistration>()
    private var authListener: FirebaseAuth.AuthStateListener? = null
    private var databaseId: String = DEFAULT_DB_ID

    val isConfigured: Boolean
        get() = BuildConfig.HAS_GOOGLE_SERVICES && auth != null && db != null

    val currentUser: FirebaseUserSummary?
        get() = auth?.currentUser?.let {
            FirebaseUserSummary(
                uid = it.uid,
                email = it.email.orEmpty(),
                displayName = it.displayName.orEmpty()
            )
        }

    fun initialize(firestoreDbId: String = DEFAULT_DB_ID) {
        if (!BuildConfig.HAS_GOOGLE_SERVICES) return
        databaseId = firestoreDbId.ifBlank { DEFAULT_DB_ID }
        runCatching {
            val app = FirebaseApp.getApps(context).firstOrNull() ?: FirebaseApp.initializeApp(context) ?: return
            auth = FirebaseAuth.getInstance(app)
            db = FirebaseFirestore.getInstance(app, databaseId)

            val webClientId = resolveWebClientId()
            if (webClientId.isNotBlank()) {
                val gso = GoogleSignInOptions.Builder(GoogleSignInOptions.DEFAULT_SIGN_IN)
                    .requestIdToken(webClientId)
                    .requestEmail()
                    .build()
                @Suppress("DEPRECATION")
                signInClient = GoogleSignIn.getClient(context, gso)
            }

            val listener = FirebaseAuth.AuthStateListener { fa ->
                val user = fa.currentUser
                clearFirestoreListeners()
                if (user != null) {
                    onUserChanged(
                        FirebaseUserSummary(
                            uid = user.uid,
                            email = user.email.orEmpty(),
                            displayName = user.displayName.orEmpty()
                        )
                    )
                    subscribeUserData(user.uid)
                    refreshFcmToken()
                } else {
                    onUserChanged(null)
                }
            }
            authListener = listener
            auth?.addAuthStateListener(listener)
        }.onFailure { err ->
            onError("Firebase init failed: ${err.message}")
        }
    }

    @SuppressLint("DiscouragedApi")
    private fun resolveWebClientId(): String {
        val resId = context.resources.getIdentifier("default_web_client_id", "string", context.packageName)
        return if (resId != 0) context.getString(resId) else ""
    }

    fun buildSignInIntent(): Intent? {
        if (!isConfigured) {
            onError("Add google-services.json and register your SHA-1 in Firebase Console to enable Google Sign-In.")
            return null
        }
        val client = signInClient ?: run {
            onError("default_web_client_id missing — verify Web OAuth client is enabled in Firebase Console.")
            return null
        }
        return client.signInIntent
    }

    fun handleSignInResult(
        data: Intent?,
        onIdToken: ((String) -> Unit)? = null,
        onTokenError: ((String) -> Unit)? = null
    ) {
        val fa = auth ?: run {
            onTokenError?.invoke("Firebase Auth is not initialized in Jarvis.")
            return
        }
        runCatching {
            val task = GoogleSignIn.getSignedInAccountFromIntent(data)
            val account = task.getResult(ApiException::class.java)
            val idToken = account.idToken ?: error("Google Sign-In returned no ID token.")
            val cred = GoogleAuthProvider.getCredential(idToken, null)
            fa.signInWithCredential(cred)
                .addOnSuccessListener {
                    onIdToken?.invoke(idToken)
                }
                .addOnFailureListener { err ->
                    val msg = "Firebase Auth failed: ${err.message}"
                    onError(msg)
                    onTokenError?.invoke(msg)
                }
        }.onFailure { err ->
            val msg = "Google Sign-In cancelled or failed: ${err.message}"
            onError(msg)
            onTokenError?.invoke(msg)
        }
    }

    fun signOut() {
        clearFirestoreListeners()
        auth?.signOut()
        signInClient?.signOut()
        onUserChanged(null)
    }

    fun refreshFcmToken() {
        if (!BuildConfig.HAS_GOOGLE_SERVICES) return
        runCatching {
            FirebaseMessaging.getInstance().token.addOnSuccessListener { token ->
                if (!token.isNullOrBlank()) {
                    prefs.fcmToken = token
                    onFcmToken(token)
                }
            }
        }
    }

    private fun subscribeUserData(uid: String) {
        val store = db ?: return
        listeners.add(
            store.collection("memories")
                .whereEqualTo("ownerId", uid)
                .addSnapshotListener { snap, err ->
                    if (err != null) {
                        onError("Memories sync error: ${err.message}")
                        return@addSnapshotListener
                    }
                    val items = snap?.documents.orEmpty()
                        .sortedByDescending { it.getString("createdAt").orEmpty() }
                        .map { d ->
                            MemoryItem(
                                id = d.id,
                                fact = d.getString("fact").orEmpty(),
                                category = d.getString("category").orEmpty().ifBlank { "general" }
                            )
                        }
                    onMemories(items)
                }
        )
        listeners.add(
            store.collection("notes")
                .whereEqualTo("ownerId", uid)
                .addSnapshotListener { snap, err ->
                    if (err != null) {
                        onError("Notes sync error: ${err.message}")
                        return@addSnapshotListener
                    }
                    val items = snap?.documents.orEmpty()
                        .sortedByDescending { it.getString("updatedAt").orEmpty() }
                        .map { d ->
                            NoteItem(
                                id = d.id,
                                title = d.getString("title").orEmpty().ifBlank { "Note" },
                                content = d.getString("content").orEmpty()
                            )
                        }
                    onNotes(items)
                }
        )
        listeners.add(
            store.collection("reminders")
                .whereEqualTo("ownerId", uid)
                .addSnapshotListener { snap, err ->
                    if (err != null) {
                        onError("Reminders sync error: ${err.message}")
                        return@addSnapshotListener
                    }
                    val items = snap?.documents.orEmpty()
                        .sortedByDescending { it.getString("createdAt").orEmpty() }
                        .map { d ->
                            ReminderItem(
                                id = d.id,
                                text = d.getString("text").orEmpty(),
                                dueAt = d.getString("dueAt").orEmpty(),
                                completed = d.getBoolean("completed") == true
                            )
                        }
                    onReminders(items)
                }
        )
    }

    fun addMemory(fact: String, category: String): Boolean {
        val uid = auth?.currentUser?.uid ?: return false
        val store = db ?: return false
        val now = Instant.now().toString()
        store.collection("memories").add(
            mapOf("ownerId" to uid, "fact" to fact, "category" to category, "createdAt" to now)
        ).addOnFailureListener { onError("Save memory failed: ${it.message}") }
        return true
    }

    fun deleteMemory(id: String): Boolean {
        val store = db ?: return false
        if (auth?.currentUser == null) return false
        store.collection("memories").document(id).delete()
            .addOnFailureListener { onError("Delete memory failed: ${it.message}") }
        return true
    }

    fun addNote(title: String, content: String): Boolean {
        val uid = auth?.currentUser?.uid ?: return false
        val store = db ?: return false
        val now = Instant.now().toString()
        store.collection("notes").add(
            mapOf("ownerId" to uid, "title" to title, "content" to content, "createdAt" to now, "updatedAt" to now)
        ).addOnFailureListener { onError("Save note failed: ${it.message}") }
        return true
    }

    fun deleteNote(id: String): Boolean {
        val store = db ?: return false
        if (auth?.currentUser == null) return false
        store.collection("notes").document(id).delete()
            .addOnFailureListener { onError("Delete note failed: ${it.message}") }
        return true
    }

    fun addReminder(text: String, dueAt: String): Boolean {
        val uid = auth?.currentUser?.uid ?: return false
        val store = db ?: return false
        val now = Instant.now().toString()
        store.collection("reminders").add(
            mapOf(
                "ownerId" to uid,
                "text" to text,
                "dueAt" to dueAt,
                "completed" to false,
                "notified" to false,
                "createdAt" to now
            )
        ).addOnFailureListener { onError("Save reminder failed: ${it.message}") }
        return true
    }

    fun completeReminder(id: String): Boolean {
        val store = db ?: return false
        if (auth?.currentUser == null) return false
        store.collection("reminders").document(id).update("completed", true)
            .addOnFailureListener { onError("Update reminder failed: ${it.message}") }
        return true
    }

    fun deleteReminder(id: String): Boolean {
        val store = db ?: return false
        if (auth?.currentUser == null) return false
        store.collection("reminders").document(id).delete()
            .addOnFailureListener { onError("Delete reminder failed: ${it.message}") }
        return true
    }

    private fun clearFirestoreListeners() {
        listeners.forEach { runCatching { it.remove() } }
        listeners.clear()
    }

    fun release() {
        clearFirestoreListeners()
        authListener?.let { auth?.removeAuthStateListener(it) }
        authListener = null
    }

    companion object {
        const val DEFAULT_DB_ID = "jarvis-db"
    }
}
