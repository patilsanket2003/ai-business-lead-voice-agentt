const express = require('express');
const { Client, LocalAuth } = require('whatsapp-web.js');
const qrcodeImage = require('qrcode');
const path = require('path');
const fs = require('fs');
require('dotenv').config();

const app = express();
const PORT = process.env.PORT ? parseInt(process.env.PORT, 10) : 4000;
const DATA_DIR = process.env.WHATSAPP_DATA_DIR || path.join(__dirname, '.wwebjs_auth');
const RATE_LIMIT_MS = process.env.WHATSAPP_RATE_LIMIT_MS
  ? parseInt(process.env.WHATSAPP_RATE_LIMIT_MS, 10)
  : 12000;

app.use(express.json());

let client;
let isClientReady = false;
let connectionState = 'initializing';
let latestQrDataUrl = null;
let lastError = null;

// Sequential send queue with configurable delay (10-20s) to protect the WhatsApp number
let sendChain = Promise.resolve();
let lastSendTimestamp = 0;

function enqueueSend(fn) {
  const run = async () => {
    const now = Date.now();
    const elapsed = now - lastSendTimestamp;
    if (lastSendTimestamp > 0 && elapsed < RATE_LIMIT_MS) {
      const waitMs = RATE_LIMIT_MS - elapsed;
      await new Promise((r) => setTimeout(r, waitMs));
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

function createClient() {
  if (client) {
    try { client.destroy(); } catch (_) {}
  }

  fs.mkdirSync(DATA_DIR, { recursive: true });

  const executablePath =
    process.env.PUPPETEER_EXECUTABLE_PATH ||
    (fs.existsSync('/usr/bin/chromium')
      ? '/usr/bin/chromium'
      : fs.existsSync('/usr/bin/chromium-browser')
        ? '/usr/bin/chromium-browser'
        : '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome');

  client = new Client({
    authStrategy: new LocalAuth({ dataPath: DATA_DIR }),
    authTimeoutMs: 120000,
    userAgent:
      'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36',
    puppeteer: {
      headless: true,
      executablePath,
      args: [
        '--no-sandbox',
        '--disable-setuid-sandbox',
        '--disable-dev-shm-usage',
        '--disable-blink-features=AutomationControlled',
        '--disable-gpu',
      ],
      timeout: 120000,
    },
  });

  client.on('qr', async (qr) => {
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
  });

  client.on('authenticated', () => {
    connectionState = 'authenticated';
    latestQrDataUrl = null;
    lastError = null;
  });

  client.on('ready', () => {
    connectionState = 'connected';
    isClientReady = true;
    latestQrDataUrl = null;
    lastError = null;
    console.log('WhatsApp client is ready');
  });

  client.on('auth_failure', (msg) => {
    connectionState = 'auth_failure';
    isClientReady = false;
    lastError = msg || 'Authentication failed';
  });

  client.on('disconnected', (reason) => {
    connectionState = 'disconnected';
    isClientReady = false;
    lastError = String(reason || 'Disconnected');
    setTimeout(startClient, 5000);
  });

  return client;
}

async function startClient() {
  createClient();
  connectionState = 'initializing';
  try {
    await client.initialize();
  } catch (err) {
    lastError = err.message;
    connectionState = 'error';
    console.error('WhatsApp initialize error:', err.message);
    setTimeout(startClient, 5000);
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

async function handleSend(req, res) {
  if (!isClientReady) {
    return res.status(503).json({
      success: false,
      error: 'WhatsApp client is not connected. Scan QR code in Dashboard first.',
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
      const chatId = `${normalizedPhone}@c.us`;
      await client.sendMessage(chatId, String(message));
    });
    res.json({ success: true, phone: normalizedPhone, message: 'WhatsApp message sent' });
  } catch (err) {
    res.status(500).json({ success: false, error: err.message });
  }
}

app.post('/send', handleSend);
app.post('/send-whatsapp', handleSend);

app.listen(PORT, '0.0.0.0', () => {
  console.log(`WhatsApp service listening on port ${PORT} (rate limit: ${RATE_LIMIT_MS}ms)`);
  startClient();
});

