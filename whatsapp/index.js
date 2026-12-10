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
const DATA_DIR = process.env.WHATSAPP_DATA_DIR || path.join(__dirname, '.baileys_auth');
const RATE_LIMIT_MS = process.env.WHATSAPP_RATE_LIMIT_MS
  ? parseInt(process.env.WHATSAPP_RATE_LIMIT_MS, 10)
  : 12000;

app.use(express.json());

let sock = null;
let isClientReady = false;
let connectionState = 'initializing';
let latestQrDataUrl = null;
let lastError = null;
let reconnectTimer = null;
let startGeneration = 0;

// Sequential send queue with configurable delay (10-20s) to protect the WhatsApp number
let sendChain = Promise.resolve();
let lastSendTimestamp = 0;

function enqueueSend(fn) {
  const run = async () => {
    const now = Date.now();
    const elapsed = now - lastSendTimestamp;
    if (lastSendTimestamp > 0 && elapsed < RATE_LIMIT_MS) {
      await new Promise((r) => setTimeout(r, RATE_LIMIT_MS - elapsed));
    }
    try {
      return await fn();
    } finally {
      lastSendTimestamp = Date.now();
    }
  };
  const next = sendChain.then(run, run);
  sendChain = next.catch(() => {});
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

function clearAuthDir() {
  try {
    fs.rmSync(DATA_DIR, { recursive: true, force: true });
    fs.mkdirSync(DATA_DIR, { recursive: true });
  } catch (err) {
    console.error('Failed clearing auth dir:', err.message);
  }
}

async function startClient() {
  const myGen = ++startGeneration;
  if (reconnectTimer) {
    clearTimeout(reconnectTimer);
    reconnectTimer = null;
  }
  if (sock) {
    try {
      sock.ev.removeAllListeners();
      sock.end(undefined);
    } catch (_) {}
    sock = null;
  }

  fs.mkdirSync(DATA_DIR, { recursive: true });
  isClientReady = false;
  connectionState = 'initializing';
  latestQrDataUrl = null;

  try {
    const { state, saveCreds } = await useMultiFileAuthState(DATA_DIR);
    let version;
    try {
      const latest = await fetchLatestBaileysVersion();
      version = latest.version;
      console.log('Using WhatsApp Web protocol version:', version.join('.'));
    } catch (verErr) {
      console.warn('Could not fetch latest WA version, using default:', verErr.message);
    }

    if (myGen !== startGeneration) return;

    sock = makeWASocket({
      ...(version ? { version } : {}),
      auth: state,
      logger: pino({ level: 'silent' }),
      browser: Browsers.macOS('Chrome'),
      syncFullHistory: false,
      markOnlineOnConnect: false,
      connectTimeoutMs: 60000,
    });

    sock.ev.on('creds.update', saveCreds);

    sock.ev.on('connection.update', async (update) => {
      if (myGen !== startGeneration) return;
      const { connection, lastDisconnect, qr } = update;

      if (qr) {
        connectionState = 'qr_ready';
        isClientReady = false;
        lastError = null;
        try {
          latestQrDataUrl = await qrcodeImage.toDataURL(qr, {
            scale: 8,
            margin: 2,
            color: { dark: '#000000', light: '#FFFFFF' },
          });
        } catch (err) {
          lastError = `Failed generating QR: ${err.message}`;
        }
      }

      if (connection === 'open') {
        connectionState = 'connected';
        isClientReady = true;
        latestQrDataUrl = null;
        lastError = null;
        console.log('WhatsApp Multi-Device client connected!');
      } else if (connection === 'close') {
        isClientReady = false;
        const statusCode = lastDisconnect?.error?.output?.statusCode;
        const reasonText = lastDisconnect?.error?.message || 'Connection closed';
        console.warn('WhatsApp connection closed:', statusCode, reasonText);

        // 401 = loggedOut or bad session; 405/515 after pairing often needs clean restart or auth reset
        if (statusCode === DisconnectReason.loggedOut) {
          connectionState = 'logged_out';
          lastError = 'Session logged out. Resetting for a fresh QR...';
          clearAuthDir();
          reconnectTimer = setTimeout(startClient, 2000);
        } else if (statusCode === DisconnectReason.restartRequired) {
          connectionState = 'restarting';
          lastError = null;
          reconnectTimer = setTimeout(startClient, 1000);
        } else {
          connectionState = 'disconnected';
          lastError = `${reasonText} (code ${statusCode || 'unknown'})`;
          reconnectTimer = setTimeout(startClient, 4000);
        }
      }
    });
  } catch (err) {
    lastError = err.message;
    connectionState = 'error';
    console.error('WhatsApp startClient error:', err.message);
    reconnectTimer = setTimeout(startClient, 5000);
  }
}

app.get('/status', (req, res) => {
  res.json({
    status: connectionState,
    ready: isClientReady,
    has_qr: Boolean(latestQrDataUrl),
    rate_limit_ms: RATE_LIMIT_MS,
    error: lastError,
  });
});

app.get('/health', (req, res) => {
  res.json({ status: 'ok', whatsapp_ready: isClientReady, state: connectionState });
});

app.get('/qr', (req, res) => {
  res.json({
    ready: isClientReady,
    status: connectionState,
    qr_data_url: latestQrDataUrl,
    error: lastError,
  });
});

app.post('/pairing-code', async (req, res) => {
  if (isClientReady) {
    return res.status(400).json({ success: false, error: 'WhatsApp is already connected.' });
  }
  const { phone } = req.body || {};
  const normalizedPhone = normalizePhoneNumber(phone);
  if (!normalizedPhone) {
    return res.status(400).json({
      success: false,
      error: 'Enter a valid phone number with country code (e.g. 919876543210).',
    });
  }
  if (!sock) {
    return res.status(503).json({ success: false, error: 'WhatsApp socket is initializing, try again in 3s.' });
  }
  try {
    const code = await sock.requestPairingCode(normalizedPhone);
    res.json({ success: true, pairing_code: code, phone: normalizedPhone });
  } catch (err) {
    res.status(500).json({ success: false, error: err.message });
  }
});

app.post('/reset', async (req, res) => {
  clearAuthDir();
  lastError = null;
  startClient();
  res.json({ success: true, message: 'Session cleared, generating fresh QR...' });
});

async function handleSend(req, res) {
  if (!isClientReady || !sock) {
    return res.status(503).json({
      success: false,
      error: 'WhatsApp client is not connected. Link WhatsApp in Dashboard first.',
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
    await enqueueSend(async () => {
      const jid = `${normalizedPhone}@s.whatsapp.net`;
      await sock.sendMessage(jid, { text: String(message) });
    });
    res.json({ success: true, phone: normalizedPhone, message: 'WhatsApp message sent' });
  } catch (err) {
    res.status(500).json({ success: false, error: err.message });
  }
}

app.post('/send', handleSend);
app.post('/send-whatsapp', handleSend);

app.listen(PORT, '0.0.0.0', () => {
  console.log(`WhatsApp Baileys service listening on port ${PORT} (rate limit: ${RATE_LIMIT_MS}ms)`);
  startClient();
});
