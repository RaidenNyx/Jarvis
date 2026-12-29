// Firebase Auth (Google Sign-In) & Firestore Enterprise sync client for Jarvis HUD.
// Loads the public Web SDK config from /api/firebase-config and keeps personal
// memories, notes, and reminders synced per authenticated user with deferred sign-in.

import { initializeApp } from "https://www.gstatic.com/firebasejs/11.0.2/firebase-app.js";
import {
  getAuth,
  GoogleAuthProvider,
  onAuthStateChanged,
  reauthenticateWithPopup,
  signInWithPopup,
  signOut as fbSignOut,
} from "https://www.gstatic.com/firebasejs/11.0.2/firebase-auth.js";
import {
  addDoc,
  collection,
  deleteDoc,
  doc,
  getDoc,
  getFirestore,
  onSnapshot,
  query,
  setDoc,
  updateDoc,
  where,
} from "https://www.gstatic.com/firebasejs/11.0.2/firebase-firestore.js";

const OperationType = {
  CREATE: "create",
  UPDATE: "update",
  DELETE: "delete",
  LIST: "list",
  GET: "get",
  WRITE: "write",
};

let auth = null;
let db = null;
let currentUser = null;
let enabled = false;
let unsubs = [];
const listeners = {
  auth: [],
  memories: [],
  notes: [],
  reminders: [],
  error: [],
};
const latestEvents = new Map();

function emit(channel, payload) {
  if (channel !== "error") {
    latestEvents.set(channel, payload);
  }
  for (const fn of listeners[channel] || []) {
    try {
      fn(payload);
    } catch (err) {
      console.error("JarvisCloud listener error:", err);
    }
  }
}

const YT_TOKEN_KEY = "jarvis_youtube_access_token";
const YT_EXPIRES_KEY = "jarvis_youtube_expires_at";
const WS_TOKEN_KEY = "jarvis_workspace_access_token";
const WS_EXPIRES_KEY = "jarvis_workspace_expires_at";

function handleFirestoreError(error, operationType, path, { rethrow = true, notify = !rethrow } = {}) {
  const errInfo = {
    error: error instanceof Error ? error.message : String(error),
    operationType,
    path,
  };
  console.warn("Firestore error:", errInfo.operationType, errInfo.path, errInfo.error);
  if (notify) {
    emit("error", errInfo);
  }
  if (rethrow) {
    throw new Error(errInfo.error);
  }
}

function clearSubscriptions() {
  for (const unsub of unsubs) {
    try {
      unsub();
    } catch {
      // ignore
    }
  }
  unsubs = [];
}

function sortDesc(items, field = "createdAt") {
  return [...items].sort((a, b) => String(b[field] || "").localeCompare(String(a[field] || "")));
}

function subscribeUserData(uid) {
  clearSubscriptions();

  const memQ = query(collection(db, "memories"), where("ownerId", "==", uid));
  unsubs.push(
    onSnapshot(
      memQ,
      (snap) => {
        const items = snap.docs.map((d) => ({ id: d.id, ...d.data() }));
        emit("memories", sortDesc(items));
      },
      (err) => handleFirestoreError(err, OperationType.LIST, "memories", { rethrow: false }),
    ),
  );

  const noteQ = query(collection(db, "notes"), where("ownerId", "==", uid));
  unsubs.push(
    onSnapshot(
      noteQ,
      (snap) => {
        const items = snap.docs.map((d) => ({ id: d.id, ...d.data() }));
        emit("notes", sortDesc(items, "updatedAt"));
      },
      (err) => handleFirestoreError(err, OperationType.LIST, "notes", { rethrow: false }),
    ),
  );

  const remQ = query(collection(db, "reminders"), where("ownerId", "==", uid));
  unsubs.push(
    onSnapshot(
      remQ,
      (snap) => {
        const items = snap.docs.map((d) => {
          const data = d.data();
          return {
            id: d.id,
            text: data.text,
            due_at: data.dueAt || null,
            completed: Boolean(data.completed),
            notified: Boolean(data.notified),
            created_at: data.createdAt,
            ownerId: data.ownerId,
          };
        });
        emit("reminders", sortDesc(items, "created_at"));
      },
      (err) => handleFirestoreError(err, OperationType.LIST, "reminders", { rethrow: false }),
    ),
  );
}

async function init() {
  try {
    const res = await fetch("/api/firebase-config", { cache: "no-store" });
    if (!res.ok) {
      emit("auth", { enabled: false, user: null });
      return;
    }
    const cfg = await res.json();
    if (!cfg || !cfg.projectId || !cfg.apiKey || !cfg.firestoreDatabaseId) {
      emit("auth", { enabled: false, user: null });
      return;
    }

    const app = initializeApp(cfg);
    auth = getAuth(app);
    db = getFirestore(app, cfg.firestoreDatabaseId);
    enabled = true;

    onAuthStateChanged(auth, (user) => {
      const prevUid = currentUser?.uid || null;
      const nextUid = user?.uid || null;
      currentUser = user || null;
      if (prevUid && prevUid !== nextUid) {
        clearSubscriptions();
        clearYouTubeToken();
        clearWorkspaceToken();
        emit("memories", []);
        emit("notes", []);
        emit("reminders", []);
      }
      if (user) {
        subscribeUserData(user.uid);
      } else {
        clearSubscriptions();
      }
      emit("auth", { enabled: true, user: currentUser });
    });
  } catch (err) {
    console.warn("Firebase init skipped:", err);
    emit("auth", { enabled: false, user: null });
  }
}

async function signIn() {
  if (!enabled || !auth) return null;
  const standaloneUrl = new URL(window.location.href);
  const provider = new GoogleAuthProvider();
  provider.setCustomParameters({ prompt: "select_account" });
  try {
    const result = await signInWithPopup(auth, provider);
    return result.user;
  } catch (err) {
    const code = err?.code || "";
    if (standaloneUrl.hostname === "127.0.0.1" && code === "auth/unauthorized-domain") {
      standaloneUrl.hostname = "localhost";
    }
    const needsBrowserLink =
      window.self !== window.top ||
      code === "auth/popup-blocked" ||
      code === "auth/popup-closed-by-user" ||
      code === "auth/cancelled-popup-request" ||
      code === "auth/unauthorized-domain";
    emit("error", {
      error: err?.message || "Sign-in could not complete.",
      code,
      needsBrowserLink,
      standaloneUrl: standaloneUrl.toString(),
    });
    return null;
  }
}

async function requireUser() {
  if (!enabled) return null;
  if (auth.currentUser) return auth.currentUser;
  return await signIn();
}

function nowIso() {
  return new Date().toISOString();
}

function parseDueIso(raw) {
  const text = String(raw || "").trim();
  if (!text) return "";
  const rel = text.match(/^(?:in\s+)?(\d+)\s*(s|sec|secs|second|seconds|m|min|mins|minute|minutes|h|hr|hrs|hour|hours|d|day|days)$/i);
  if (rel) {
    const amount = Number(rel[1]);
    const unit = rel[2].toLowerCase();
    const mult = unit.startsWith("s") ? 1000 : unit.startsWith("m") ? 60000 : unit.startsWith("h") ? 3600000 : 86400000;
    return new Date(Date.now() + amount * mult).toISOString();
  }
  const tmr = text.match(/^tomorrow(?:\s+(?:at\s+)?(\d{1,2})(?::(\d{2}))?\s*(am|pm)?)?$/i);
  if (tmr) {
    let hour = tmr[1] ? Number(tmr[1]) : 9;
    const minute = tmr[2] ? Number(tmr[2]) : 0;
    const mer = (tmr[3] || "").toLowerCase();
    if (mer === "pm" && hour < 12) hour += 12;
    else if (mer === "am" && hour === 12) hour = 0;
    if (hour >= 0 && hour <= 23 && minute >= 0 && minute <= 59) {
      const target = new Date();
      target.setDate(target.getDate() + 1);
      target.setHours(hour, minute, 0, 0);
      return target.toISOString();
    }
  }
  const hm = text.match(/^(\d{1,2}):(\d{2})(?:\s*(am|pm))?$/i);
  if (hm) {
    let hour = Number(hm[1]);
    const minute = Number(hm[2]);
    const mer = (hm[3] || "").toLowerCase();
    if (mer === "pm" && hour < 12) hour += 12;
    else if (mer === "am" && hour === 12) hour = 0;
    if (hour >= 0 && hour <= 23 && minute >= 0 && minute <= 59) {
      const target = new Date();
      target.setHours(hour, minute, 0, 0);
      if (target.getTime() <= Date.now()) target.setDate(target.getDate() + 1);
      return target.toISOString();
    }
  }
  const parsed = Date.parse(text);
  if (!Number.isNaN(parsed)) return new Date(parsed).toISOString();
  return text.slice(0, 64);
}

function saveYouTubeToken(accessToken) {
  if (!accessToken) return;
  try {
    sessionStorage.setItem(YT_TOKEN_KEY, String(accessToken));
    sessionStorage.setItem(YT_EXPIRES_KEY, String(Date.now() + 55 * 60 * 1000));
  } catch {
    // ignore
  }
}

function clearYouTubeToken() {
  try {
    sessionStorage.removeItem(YT_TOKEN_KEY);
    sessionStorage.removeItem(YT_EXPIRES_KEY);
  } catch {
    // ignore
  }
}

function getYouTubeAccessToken() {
  try {
    const token = sessionStorage.getItem(YT_TOKEN_KEY) || "";
    const exp = Number(sessionStorage.getItem(YT_EXPIRES_KEY) || 0);
    if (token && Date.now() < exp) return token;
    clearYouTubeToken();
  } catch {
    // ignore
  }
  return "";
}

function saveWorkspaceToken(accessToken) {
  if (!accessToken) return;
  try {
    sessionStorage.setItem(WS_TOKEN_KEY, String(accessToken));
    sessionStorage.setItem(WS_EXPIRES_KEY, String(Date.now() + 55 * 60 * 1000));
  } catch {
    // ignore
  }
}

function clearWorkspaceToken() {
  try {
    sessionStorage.removeItem(WS_TOKEN_KEY);
    sessionStorage.removeItem(WS_EXPIRES_KEY);
  } catch {
    // ignore
  }
}

function getGoogleWorkspaceToken() {
  try {
    const token = sessionStorage.getItem(WS_TOKEN_KEY) || "";
    const exp = Number(sessionStorage.getItem(WS_EXPIRES_KEY) || 0);
    if (token && Date.now() < exp) return token;
    clearWorkspaceToken();
  } catch {
    // ignore
  }
  return "";
}

window.JarvisCloud = {
  isEnabled: () => enabled,
  isSignedIn: () => Boolean(enabled && currentUser),
  getUser: () => currentUser,
  getYouTubeAccessToken,
  getGoogleWorkspaceToken,
  clearYouTubeToken,
  clearWorkspaceToken,
  on(channel, fn) {
    if (!listeners[channel] || typeof fn !== "function") return;
    listeners[channel].push(fn);
    if (channel !== "error" && latestEvents.has(channel)) {
      try {
        fn(latestEvents.get(channel));
      } catch (err) {
        console.error("JarvisCloud listener error:", err);
      }
    }
  },
  signIn,
  switchAccount: () => signIn(),
  async linkYouTube() {
    if (!enabled || !auth) return { ok: false, error: "Firebase auth is not configured." };
    const provider = new GoogleAuthProvider();
    provider.addScope("https://www.googleapis.com/auth/youtube.readonly");
    const prevUid = auth.currentUser?.uid || null;
    if (auth.currentUser?.email) {
      provider.setCustomParameters({ login_hint: auth.currentUser.email });
    }
    try {
      const result = prevUid
        ? await reauthenticateWithPopup(auth.currentUser, provider)
        : await signInWithPopup(auth, provider);
      if (prevUid && result.user?.uid !== prevUid) {
        return {
          ok: false,
          error: "Please select the same Google account that is currently signed in.",
        };
      }
      const cred = GoogleAuthProvider.credentialFromResult(result);
      const token = cred?.accessToken || "";
      if (token) saveYouTubeToken(token);
      return {
        ok: true,
        user: result.user?.email || result.user?.displayName || "YouTube linked",
        hasToken: Boolean(token),
      };
    } catch (err) {
      if (err?.code === "auth/user-mismatch") {
        return {
          ok: false,
          error: "Please select the same Google account that is currently signed in.",
        };
      }
      return { ok: false, error: err?.message || "Could not link YouTube account." };
    }
  },
  async linkCalendarGmail() {
    if (!enabled || !auth) return { ok: false, error: "Firebase auth is not configured." };
    const provider = new GoogleAuthProvider();
    provider.addScope("https://www.googleapis.com/auth/calendar.readonly");
    provider.addScope("https://www.googleapis.com/auth/gmail.readonly");
    const prevUid = auth.currentUser?.uid || null;
    if (auth.currentUser?.email) {
      provider.setCustomParameters({ login_hint: auth.currentUser.email });
    }
    try {
      const result = prevUid
        ? await reauthenticateWithPopup(auth.currentUser, provider)
        : await signInWithPopup(auth, provider);
      if (prevUid && result.user?.uid !== prevUid) {
        return {
          ok: false,
          error: "Please select the same Google account that is currently signed in.",
        };
      }
      const cred = GoogleAuthProvider.credentialFromResult(result);
      const token = cred?.accessToken || "";
      if (token) saveWorkspaceToken(token);
      return {
        ok: true,
        user: result.user?.email || result.user?.displayName || "Workspace linked",
        hasToken: Boolean(token),
      };
    } catch (err) {
      if (err?.code === "auth/user-mismatch") {
        return {
          ok: false,
          error: "Please select the same Google account that is currently signed in.",
        };
      }
      return { ok: false, error: err?.message || "Could not link Calendar & Gmail." };
    }
  },
  async signOut() {
    clearYouTubeToken();
    clearWorkspaceToken();
    if (!auth) return;
    await fbSignOut(auth);
  },
  async addMemory(fact, category = "fact") {
    const user = await requireUser();
    if (!user) return false;
    const payload = {
      ownerId: user.uid,
      fact: String(fact || "").trim().slice(0, 2000),
      category: String(category || "general").trim().toLowerCase().slice(0, 40) || "general",
      createdAt: nowIso(),
    };
    if (!payload.fact) return false;
    try {
      await addDoc(collection(db, "memories"), payload);
      return true;
    } catch (err) {
      handleFirestoreError(err, OperationType.CREATE, "memories");
    }
  },
  async deleteMemory(id) {
    const user = await requireUser();
    if (!user || !id) return false;
    try {
      await deleteDoc(doc(db, "memories", id));
      return true;
    } catch (err) {
      handleFirestoreError(err, OperationType.DELETE, `memories/${id}`);
    }
  },
  async addNote(title, content) {
    const user = await requireUser();
    if (!user) return false;
    const cleanContent = String(content || "").trim().slice(0, 5000);
    if (!cleanContent) return false;
    const ts = nowIso();
    const payload = {
      ownerId: user.uid,
      title: String(title || cleanContent.slice(0, 32) || "Quick Note").trim().slice(0, 120),
      content: cleanContent,
      createdAt: ts,
      updatedAt: ts,
    };
    try {
      await addDoc(collection(db, "notes"), payload);
      return true;
    } catch (err) {
      handleFirestoreError(err, OperationType.CREATE, "notes");
    }
  },
  async deleteNote(id) {
    const user = await requireUser();
    if (!user || !id) return false;
    try {
      await deleteDoc(doc(db, "notes", id));
      return true;
    } catch (err) {
      handleFirestoreError(err, OperationType.DELETE, `notes/${id}`);
    }
  },
  async addReminder(text, dueRaw = "") {
    const user = await requireUser();
    if (!user) return false;
    const cleanText = String(text || "").trim().slice(0, 500);
    if (!cleanText) return false;
    const payload = {
      ownerId: user.uid,
      text: cleanText,
      dueAt: parseDueIso(dueRaw),
      completed: false,
      notified: false,
      createdAt: nowIso(),
    };
    try {
      await addDoc(collection(db, "reminders"), payload);
      return true;
    } catch (err) {
      handleFirestoreError(err, OperationType.CREATE, "reminders");
    }
  },
  async completeReminder(id) {
    const user = await requireUser();
    if (!user || !id) return false;
    try {
      await updateDoc(doc(db, "reminders", id), { completed: true, notified: true });
      return true;
    } catch (err) {
      handleFirestoreError(err, OperationType.UPDATE, `reminders/${id}`);
    }
  },
  async deleteReminder(id) {
    const user = await requireUser();
    if (!user || !id) return false;
    try {
      await deleteDoc(doc(db, "reminders", id));
      return true;
    } catch (err) {
      handleFirestoreError(err, OperationType.DELETE, `reminders/${id}`);
    }
  },
  async saveKeyVault(bundleJsonString) {
    const user = await requireUser();
    if (!user) return false;
    const bundle = String(bundleJsonString || "").trim();
    if (!bundle || bundle.length > 16000) {
      throw new Error("Encrypted vault bundle is empty or exceeds the 16 KB limit.");
    }
    try {
      await setDoc(doc(db, "keyVaults", user.uid), {
        ownerId: user.uid,
        bundle,
        updatedAt: nowIso(),
      });
      return true;
    } catch (err) {
      handleFirestoreError(err, OperationType.WRITE, `keyVaults/${user.uid}`);
    }
  },
  async loadKeyVault() {
    const user = await requireUser();
    if (!user) return null;
    try {
      const snap = await getDoc(doc(db, "keyVaults", user.uid));
      if (!snap.exists()) return null;
      return snap.data() || null;
    } catch (err) {
      handleFirestoreError(err, OperationType.GET, `keyVaults/${user.uid}`);
    }
  },
  async deleteKeyVault() {
    const user = await requireUser();
    if (!user) return false;
    try {
      await deleteDoc(doc(db, "keyVaults", user.uid));
      return true;
    } catch (err) {
      handleFirestoreError(err, OperationType.DELETE, `keyVaults/${user.uid}`);
    }
  },
};

window.dispatchEvent(new CustomEvent("jarvis-cloud-ready"));

init();
