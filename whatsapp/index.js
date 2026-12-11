import express from 'express';
import makeWASocket, {
  Browsers,
  DisconnectReason,
  fetchLatestBaileysVersion,
  useMultiFileAuthState,
} from '@whiskeysockets/baileys';
import qrcodeImage from 'qrcode';
import pino from 'pino';
import path from 'path';
import fs from 'fs';
import { fileURLToPath } from 'url';
import dotenv from 'dotenv';

dotenv.config();

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const app = express();
const PORT = process.env.PORT ? parseInt(process.env.PORT, 10) : 4000;
const BASE_DATA_DIR = process.env.WHATSAPP_DATA_DIR || path.join(__dirname, '.baileys_auth');
const USERS_DIR = path.join(BASE_DATA_DIR, 'users');
const RATE_LIMIT_MS = process.env.WHATSAPP_RATE_LIMIT_MS
  ? parseInt(process.env.WHATSAPP_RATE_LIMIT_MS, 10)
  : 12000;

app.use(express.json());

const sessions = new Map();

function sanitizeUserId(raw) {
  if (!raw) return null;
  const val = String(raw).trim();
  if (!/^[a-zA-Z0-9_-]{4,64}$/.test(val)) return null;
  return val;
}

function getOrCreateSession(userId) {
  let sess = sessions.get(userId);
  if (!sess) {
    sess = {
      userId,
      dataDir: path.join(USERS_DIR, userId),
      sock: null,
      isClientReady: false,
      connectionState: 'disconnected',
      latestQrDataUrl: null,
      lastError: null,
      reconnectTimer: null,
      startGeneration: 0,
      sendChain: Promise.resolve(),
      lastSendTimestamp: 0,
    };
    sessions.set(userId, sess);
  }
  return sess;
}

function enqueueSend(sess, fn) {
  const run = async () => {
    const now = Date.now();
    const elapsed = now - sess.lastSendTimestamp;
    if (sess.lastSendTimestamp > 0 && elapsed < RATE_LIMIT_MS) {
      await new Promise((r) => setTimeout(r, RATE_LIMIT_MS - elapsed));
    }
    try {
      return await fn();
    } finally {
      sess.lastSendTimestamp = Date.now();
    }
  };
  const next = sess.sendChain.then(run, run);
  sess.sendChain = next.catch(() => {});
  return next;
}

function normalizePhoneNumber(phone) {
  if (!phone) return null;
  let cleaned = String(phone).replace(/\D/g, '');
  if (cleaned.length === 10) {
    cleaned = '91' + cleaned;
  }
  if (cleaned.length < 11 || cleaned.length > 15) {
    return null;
  }
  return cleaned;
}

function clearUserAuthDir(sess) {
  try {
    fs.rmSync(sess.dataDir, { recursive: true, force: true });
    fs.mkdirSync(sess.dataDir, { recursive: true });
  } catch (err) {
    console.error(`Failed clearing auth dir for ${sess.userId}:`, err.message);
  }
}

async function startUserClient(userId) {
  const sess = getOrCreateSession(userId);
  const myGen = ++sess.startGeneration;

  if (sess.reconnectTimer) {
    clearTimeout(sess.reconnectTimer);
    sess.reconnectTimer = null;
  }
  if (sess.sock) {
    try {
      sess.sock.ev.removeAllListeners();
      sess.sock.end(undefined);
    } catch (_) {}
    sess.sock = null;
  }

  fs.mkdirSync(sess.dataDir, { recursive: true });
  sess.isClientReady = false;
  sess.connectionState = 'initializing';
  sess.latestQrDataUrl = null;

  try {
    const { state, saveCreds } = await useMultiFileAuthState(sess.dataDir);
    let version;
    try {
      const latest = await fetchLatestBaileysVersion();
      version = latest.version;
    } catch (verErr) {
      console.warn(`[${userId}] Using default WA version:`, verErr.message);
    }

    if (myGen !== sess.startGeneration) return;

    const sock = makeWASocket({
      ...(version ? { version } : {}),
      auth: state,
      logger: pino({ level: 'silent' }),
      browser: Browsers.macOS('Chrome'),
      syncFullHistory: false,
      markOnlineOnConnect: false,
      connectTimeoutMs: 60000,
    });
    sess.sock = sock;

    sock.ev.on('creds.update', saveCreds);

    sock.ev.on('connection.update', async (update) => {
      if (myGen !== sess.startGeneration) return;
      const { connection, lastDisconnect, qr } = update;

      if (qr) {
        sess.connectionState = 'qr_ready';
        sess.isClientReady = false;
        sess.lastError = null;
        try {
          sess.latestQrDataUrl = await qrcodeImage.toDataURL(qr, {
            scale: 8,
            margin: 2,
            color: { dark: '#000000', light: '#FFFFFF' },
          });
        } catch (err) {
          sess.lastError = `Failed generating QR: ${err.message}`;
        }
      }

      if (connection === 'open') {
        sess.connectionState = 'connected';
        sess.isClientReady = true;
        sess.latestQrDataUrl = null;
        sess.lastError = null;
        console.log(`[${userId}] WhatsApp Multi-Device connected!`);
      } else if (connection === 'close') {
        sess.isClientReady = false;
        const statusCode = lastDisconnect?.error?.output?.statusCode;
        const reasonText = lastDisconnect?.error?.message || 'Connection closed';
        console.warn(`[${userId}] WhatsApp closed:`, statusCode, reasonText);

        if (statusCode === DisconnectReason.loggedOut) {
          sess.connectionState = 'logged_out';
          sess.lastError = 'Session logged out. Resetting for a fresh QR...';
          clearUserAuthDir(sess);
          sess.reconnectTimer = setTimeout(() => startUserClient(userId), 2000);
        } else if (statusCode === DisconnectReason.restartRequired) {
          sess.connectionState = 'restarting';
          sess.lastError = null;
          sess.reconnectTimer = setTimeout(() => startUserClient(userId), 1000);
        } else {
          sess.connectionState = 'disconnected';
          sess.lastError = `${reasonText} (code ${statusCode || 'unknown'})`;
          sess.reconnectTimer = setTimeout(() => startUserClient(userId), 4000);
        }
      }
    });
  } catch (err) {
    sess.lastError = err.message;
    sess.connectionState = 'error';
    console.error(`[${userId}] startUserClient error:`, err.message);
    sess.reconnectTimer = setTimeout(() => startUserClient(userId), 5000);
  }
}

function ensureUserStarted(userId) {
  const sess = getOrCreateSession(userId);
  if (!sess.sock && sess.connectionState === 'disconnected') {
    startUserClient(userId);
  }
  return sess;
}

function bootstrapExistingSessions() {
  fs.mkdirSync(USERS_DIR, { recursive: true });
  const entries = fs.readdirSync(USERS_DIR, { withFileTypes: true });
  for (const entry of entries) {
    if (!entry.isDirectory()) continue;
    const uid = sanitizeUserId(entry.name);
    if (!uid) continue;
    const credsPath = path.join(USERS_DIR, uid, 'creds.json');
    if (fs.existsSync(credsPath)) {
      console.log(`Restoring persisted WhatsApp session for user ${uid}`);
      startUserClient(uid);
    }
  }
}

function requireUserId(req, res) {
  const raw = req.query?.user_id || req.body?.user_id;
  const uid = sanitizeUserId(raw);
  if (!uid) {
    res.status(400).json({ success: false, error: 'Valid user_id is required' });
    return null;
  }
  return uid;
}

app.get('/health', (req, res) => {
  res.json({
    status: 'ok',
    active_sessions: Array.from(sessions.values()).filter((s) => s.isClientReady).length,
    total_sessions: sessions.size,
  });
});

app.get('/status', (req, res) => {
  const uid = requireUserId(req, res);
  if (!uid) return;
  const sess = ensureUserStarted(uid);
  res.json({
    user_id: uid,
    status: sess.connectionState,
    ready: sess.isClientReady,
    has_qr: Boolean(sess.latestQrDataUrl),
    rate_limit_ms: RATE_LIMIT_MS,
    error: sess.lastError,
  });
});

app.get('/qr', (req, res) => {
  const uid = requireUserId(req, res);
  if (!uid) return;
  const sess = ensureUserStarted(uid);
  res.json({
    user_id: uid,
    ready: sess.isClientReady,
    status: sess.connectionState,
    qr_data_url: sess.latestQrDataUrl,
    error: sess.lastError,
  });
});

app.post('/pairing-code', async (req, res) => {
  const uid = requireUserId(req, res);
  if (!uid) return;
  const sess = ensureUserStarted(uid);
  if (sess.isClientReady) {
    return res.status(400).json({ success: false, error: 'WhatsApp is already connected for this account.' });
  }
  const normalizedPhone = normalizePhoneNumber(req.body?.phone);
  if (!normalizedPhone) {
    return res.status(400).json({
      success: false,
      error: 'Enter a valid phone number with country code (e.g. 919876543210).',
    });
  }
  if (!sess.sock) {
    return res.status(503).json({ success: false, error: 'WhatsApp socket is initializing, try again in 3s.' });
  }
  try {
    const code = await sess.sock.requestPairingCode(normalizedPhone);
    res.json({ success: true, user_id: uid, pairing_code: code, phone: normalizedPhone });
  } catch (err) {
    res.status(500).json({ success: false, error: err.message });
  }
});

app.post('/reset', async (req, res) => {
  const uid = requireUserId(req, res);
  if (!uid) return;
  const sess = getOrCreateSession(uid);
  clearUserAuthDir(sess);
  sess.lastError = null;
  startUserClient(uid);
  res.json({ success: true, user_id: uid, message: 'Session cleared, generating fresh QR...' });
});

async function handleSend(req, res) {
  const uid = requireUserId(req, res);
  if (!uid) return;
  const sess = sessions.get(uid);
  if (!sess || !sess.isClientReady || !sess.sock) {
    return res.status(503).json({
      success: false,
      error: 'WhatsApp is not connected for this user. Link your own WhatsApp in Dashboard first.',
    });
  }

  const { phone, message } = req.body || {};
  if (!phone || !message) {
    return res.status(400).json({
      success: false,
      error: 'Both phone and message are required.',
    });
  }

  const normalizedPhone = normalizePhoneNumber(phone);
  if (!normalizedPhone) {
    return res.status(400).json({
      success: false,
      error: 'Invalid phone number format.',
    });
  }

  try {
    await enqueueSend(sess, async () => {
      const jid = `${normalizedPhone}@s.whatsapp.net`;
      await sess.sock.sendMessage(jid, { text: String(message) });
    });
    res.json({ success: true, user_id: uid, phone: normalizedPhone, message: 'WhatsApp message sent' });
  } catch (err) {
    res.status(500).json({ success: false, error: err.message });
  }
}

app.post('/send', handleSend);
app.post('/send-whatsapp', handleSend);

app.listen(PORT, '0.0.0.0', () => {
  console.log(`Multi-user WhatsApp Baileys service listening on port ${PORT} (rate limit: ${RATE_LIMIT_MS}ms)`);
  bootstrapExistingSessions();
});
