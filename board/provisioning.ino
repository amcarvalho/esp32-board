// provisioning.ino: first-boot setup. The board's identity (ID + secret),
// Wi-Fi details stored on the board, and the setup hotspot with its QR
// code and setup page.
// Part of the board sketch; shared state is declared in board.ino.

// =====================================================================
//                            IDENTITY
// =====================================================================
// Crockford base32: no I, L, O or U, so IDs read back unambiguously.
const char *ID_ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ";

// Generated once on first boot and kept in flash: an 8-character ID
// (shown to owners, e.g. "K7M2-9QX4") and a 256-bit secret (never shown;
// the server will use it to know requests really come from this board).
void loadIdentity() {
  Preferences prefs;
  prefs.begin("board", false);
  boardId = prefs.getString("id", "");
  boardSecret = prefs.getString("secret", "");
  if (boardId.length() != 8 || boardSecret.length() != 64) {
    // Wi-Fi is already on (WiFi.mode), so the hardware RNG has real entropy.
    uint8_t raw[8 + 32];
    esp_fill_random(raw, sizeof(raw));
    boardId = "";
    for (int i = 0; i < 8; i++) boardId += ID_ALPHABET[raw[i] & 31];
    boardSecret = "";
    char hex[3];
    for (int i = 8; i < (int)sizeof(raw); i++) {
      snprintf(hex, sizeof(hex), "%02x", raw[i]);
      boardSecret += hex;
    }
    prefs.putString("id", boardId);
    prefs.putString("secret", boardSecret);
    Serial.println("New board identity created");
  }
  prefs.end();
}

String formattedId() {
  return boardId.substring(0, 4) + "-" + boardId.substring(4);
}

// =====================================================================
//                         SAVED WI-FI DETAILS
// =====================================================================
bool loadWifi() {
  Preferences prefs;
  prefs.begin("wifi", true);
  wifiSsid = prefs.getString("ssid", "");
  wifiPass = prefs.getString("pass", "");
  prefs.end();
  return wifiSsid.length() > 0;
}

void saveWifi(const String &ssid, const String &pass) {
  Preferences prefs;
  prefs.begin("wifi", false);
  prefs.putString("ssid", ssid);
  prefs.putString("pass", pass);
  prefs.end();
}

// BOOT held for 10 seconds (and let go): forget the Wi-Fi and restart into setup.
void forgetWifiAndRestart() {
  Serial.println("Forgetting Wi-Fi");
  Preferences prefs;
  prefs.begin("wifi", false);
  prefs.clear();
  prefs.end();
  showMessage("Wi-Fi forgotten. Restarting...", ORANGE);
  delay(1500);
  ESP.restart();
}

// BOOT held for 20 seconds: forget everything (Wi-Fi, ID and secret,
// update history) and restart as a brand-new board. To the server it's a
// new board with default settings that needs pairing; nothing of the old
// owner's can reach the next one. tellServer: first ask the server to
// delete the old ID (POST /api/board/forget). Not needed when the server
// asked for the reset; if it can't be reached, the server cleans up
// unowned boards it hasn't seen for 30 days.
void factoryReset(bool tellServer) {
  Serial.println("Factory reset");
  showMessage("Resetting...", ORANGE);
  if (tellServer && registered && WiFi.status() == WL_CONNECTED) {
    HTTPClient http;
    http.setConnectTimeout(2000);
    http.setTimeout(3000);
    beginRequest(http, serverRoot + "/api/board/forget");
    Serial.printf("Forget on the server: %d\n", http.POST(""));
    http.end();
  }
  presenceForget();  // paired phones' keys
  const char *spaces[] = {"wifi", "board", "ota"};
  for (const char *name : spaces) {
    Preferences prefs;
    prefs.begin(name, false);
    prefs.clear();
    prefs.end();
  }
  showMessage("Reset. Restarting as a new board...", ORANGE);
  delay(1500);
  ESP.restart();
}

// While BOOT is held: from 3 s a countdown to 10 s; between 10 and 20 s
// letting go forgets the Wi-Fi (wifiHoldReleased); at 20 s the board is
// reset completely. Returns true while the countdown is showing.
bool checkWifiResetHold(unsigned long heldMs) {
  if (heldMs < WIFI_RESET_COUNTDOWN_MS) return false;
  if (heldMs >= FACTORY_RESET_HOLD_MS) factoryReset(true);
  String text;
  if (heldMs < WIFI_RESET_HOLD_MS) {
    text = "Keep holding to set up new Wi-Fi: " + String((WIFI_RESET_HOLD_MS - heldMs + 999) / 1000);
  } else {
    text = "Let go: new Wi-Fi. Hold to reset all: " + String((FACTORY_RESET_HOLD_MS - heldMs + 999) / 1000);
  }
  static String lastShown;
  if (text != lastShown) {
    lastShown = text;
    drawBottomStatus(text);
  }
  return true;
}

// BOOT let go after a hold: 10-20 s means "set up new Wi-Fi".
void wifiHoldReleased(unsigned long heldMs) {
  if (heldMs >= WIFI_RESET_HOLD_MS) forgetWifiAndRestart();
}

// Connect to the saved Wi-Fi. If it isn't available (router restarting,
// out of range) keep retrying and say how to set up another network;
// holding BOOT for 10 s still works here.
void connectSavedWifi() {
  showMessage("Connecting to " + wifiSsid + "...", ORANGE);
  WiFi.mode(WIFI_STA);
  WiFi.begin(wifiSsid.c_str(), wifiPass.c_str());
  unsigned long start = millis(), lastBegin = millis(), downSince = 0;
  bool toldUser = false;
  while (WiFi.status() != WL_CONNECTED) {
    unsigned long now = millis();
    bool down = digitalRead(BUTTON_PIN) == LOW;
    if (down && !downSince) downSince = now;
    if (!down && downSince) wifiHoldReleased(now - downSince);
    if (!down) downSince = 0;
    if (downSince) checkWifiResetHold(now - downSince);

    if (!toldUser && now - start > 20000) {
      toldUser = true;
      showMessage("Can't connect to " + wifiSsid + ". Retrying...", RED);
      drawBottomStatus("To use another Wi-Fi, hold BOOT for 10 seconds");
    }
    if (now - lastBegin > 30000) {  // nudge the retry along
      lastBegin = now;
      WiFi.disconnect();
      WiFi.begin(wifiSsid.c_str(), wifiPass.c_str());
    }
    delay(50);
  }
}

// =====================================================================
//                           SETUP HOTSPOT
// =====================================================================
// The board makes its own Wi-Fi (WPA2, a new password each time) and its
// screen shows a QR code that joins it. Phones then open the setup page
// by themselves (captive portal: every web address leads to it).
WebServer *portal = nullptr;
DNSServer *portalDns = nullptr;
String apSsid, apPass;

struct ScannedNetwork { String ssid; int rssi; bool open; };
std::vector<ScannedNetwork> scanned;

enum PortalState { P_WAITING, P_CONNECTING, P_CONNECTED, P_FAILED };
PortalState portalState = P_WAITING;
String portalMessage;      // shown on the page and the screen after a failure
String pendingSsid, pendingPass;
unsigned long connectStartedAt = 0, connectedAt = 0;

String htmlEscape(const String &s) {
  String out;
  for (size_t i = 0; i < s.length(); i++) {
    char c = s[i];
    if (c == '&') out += "&amp;";
    else if (c == '<') out += "&lt;";
    else if (c == '>') out += "&gt;";
    else if (c == '"') out += "&quot;";
    else out += c;
  }
  return out;
}

void scanNetworks() {
  scanned.clear();
  int n = WiFi.scanNetworks();
  for (int i = 0; i < n; i++) {
    String ssid = WiFi.SSID(i);
    if (ssid.length() == 0 || ssid == apSsid) continue;
    bool dup = false;
    for (auto &s : scanned) {
      if (s.ssid == ssid) { dup = true; s.rssi = max(s.rssi, (int)WiFi.RSSI(i)); }
    }
    if (!dup) scanned.push_back({ssid, (int)WiFi.RSSI(i), WiFi.encryptionType(i) == WIFI_AUTH_OPEN});
  }
  WiFi.scanDelete();
  std::sort(scanned.begin(), scanned.end(), [](const ScannedNetwork &a, const ScannedNetwork &b) { return a.rssi > b.rssi; });
  Serial.printf("Setup: %d networks found\n", (int)scanned.size());
}

const char *PORTAL_STYLE =
  "<meta name=viewport content='width=device-width,initial-scale=1'>"
  "<style>body{font:16px -apple-system,Segoe UI,Roboto,sans-serif;margin:0;padding:24px;background:#f4f5f7;color:#16181d}"
  "main{max-width:420px;margin:auto}h1{font-size:1.4rem;margin:0 0 4px}.sub{color:#646b78;margin:0 0 18px}"
  ".card{background:#fff;border:1px solid #d9dce2;border-radius:14px;padding:16px;margin:0 0 14px}"
  "label.net{display:flex;gap:10px;align-items:center;padding:10px 4px;border-bottom:1px solid #eee}"
  "label.net:last-child{border:0}.rssi{margin-left:auto;color:#646b78;font-size:.8rem}"
  "input[type=text],input[type=password]{width:100%;box-sizing:border-box;font:inherit;padding:10px;border:1px solid #d9dce2;border-radius:10px;margin:6px 0 12px}"
  "button{width:100%;border:0;border-radius:12px;padding:14px;background:#0098d4;color:#fff;font:inherit;font-weight:600}"
  ".err{background:#fbebeb;color:#d4351c;border-radius:10px;padding:10px 14px;margin:0 0 14px}"
  ".note{color:#646b78;font-size:.85rem}a{color:#0098d4}</style>";

void sendSetupPage() {
  String h = "<!doctype html><html><head><meta charset=utf-8><title>Board setup</title>";
  h += PORTAL_STYLE;
  h += "</head><body><main><h1>Set up your board</h1><p class=sub>Board " + formattedId() +
       ". Pick your home Wi-Fi; it's stored on the board only.</p>";
  if (portalMessage.length()) h += "<p class=err>" + htmlEscape(portalMessage) + "</p>";
  h += "<form method=post action=/connect><div class=card>";
  if (scanned.empty()) h += "<p class=note>No networks found. <a href=/rescan>Scan again</a></p>";
  for (size_t i = 0; i < scanned.size(); i++) {
    String bars = scanned[i].rssi > -60 ? "Strong" : scanned[i].rssi > -75 ? "Good" : "Weak";
    h += "<label class=net><input type=radio name=ssid value=\"" + htmlEscape(scanned[i].ssid) + "\"" +
         (i == 0 ? " checked" : "") + "> " + htmlEscape(scanned[i].ssid) +
         (scanned[i].open ? " (open)" : "") + "<span class=rssi>" + bars + "</span></label>";
  }
  h += "<label class=net><input type=radio name=ssid value=\"\"" + String(scanned.empty() ? " checked" : "") +
       "> Other network</label><input type=text name=other placeholder='Network name (if Other)' autocomplete=off>";
  h += "</div><div class=card><label>Password<input type=password name=pass autocomplete=off></label>";
  h += "<button type=submit>Connect</button></div></form>";
  h += "<p class=note><a href=/rescan>Scan again</a> if your network isn't listed.</p></main></body></html>";
  portal->send(200, "text/html", h);
}

void sendConnectingPage() {
  String h = "<!doctype html><html><head><meta charset=utf-8><title>Connecting</title>";
  h += PORTAL_STYLE;
  h += "</head><body><main><h1 id=t>Connecting to " + htmlEscape(pendingSsid) + "...</h1>"
       "<p class=sub id=m>This takes up to 20 seconds. Watch the board's screen too: your phone may "
       "briefly lose this page while the board switches networks.</p></main><script>"
       "async function poll(){try{const r=await(await fetch('/status',{cache:'no-store'})).json();"
       "if(r.state==='connected'){t.textContent='Connected!';m.textContent='Your board is restarting. You can close this page.';return}"
       "if(r.state==='failed'){location.href='/';return}}catch(e){}setTimeout(poll,1500)}poll()</script></body></html>";
  portal->send(200, "text/html", h);
}

// Every other address (including phones' "am I online?" checks) leads to
// the setup page, which is what makes it pop up by itself.
void redirectToPortal() {
  portal->sendHeader("Location", "http://" + WiFi.softAPIP().toString() + "/", true);
  portal->send(302, "text/plain", "");
}

// The setup screen: the QR code that joins the hotspot, and the steps.
int qrX = 0, qrY = 0, qrMaxSize = 0;
bool qrCentre = false;  // in the middle of its space, not the top left
void drawQrModules(esp_qrcode_handle_t qr) {
  int n = esp_qrcode_get_size(qr);
  int scale = max(1, qrMaxSize / (n + 4));  // 2-module quiet zone each side
  int size = (n + 4) * scale;
  if (qrCentre) {
    qrX += (qrMaxSize - size) / 2;
    qrY += (qrMaxSize - size) / 2;
  }
  gfx->fillRect(qrX, qrY, size, size, WHITE);
  for (int y = 0; y < n; y++)
    for (int x = 0; x < n; x++)
      if (esp_qrcode_get_module(qr, x, y))
        gfx->fillRect(qrX + (x + 2) * scale, qrY + (y + 2) * scale, scale, scale, BLACK);
}

// False if the text doesn't fit in a code.
bool drawQr(const String &text, int x, int y, int maxSize, bool centre) {
  qrX = x; qrY = y; qrMaxSize = maxSize; qrCentre = centre;
  esp_qrcode_config_t cfg = ESP_QRCODE_CONFIG_DEFAULT();
  cfg.display_func = drawQrModules;
  cfg.max_qrcode_version = 10;  // a long name and password; the smallest that fits is used
  cfg.qrcode_ecc_level = ESP_QRCODE_ECC_LOW;
  return esp_qrcode_generate(&cfg, text.c_str()) == ESP_OK;
}

void drawSetupScreen() {
  gfx->fillScreen(WHITE);
  drawQr("WIFI:T:WPA;S:" + apSsid + ";P:" + apPass + ";;", 6, 10, 140, false);

  const int x = 150, w = SCREEN_WIDTH - x - 6;
  drawTextCentredY(gfx, FONT_BIG, "Set up your board", x, 8, 20, COL_TEXT);
  gfx->setFont(FONT_SMALL);
  int y = 34;
  for (const String &line : wrapText(gfx, "1. Scan the code with your phone's camera to join the board's Wi-Fi:", w)) {
    drawTextCentredY(gfx, FONT_SMALL, line, x, y, 12, COL_TEXT);
    y += 12;
  }
  y += 2;
  drawTextCentredY(gfx, FONT_PILL, apSsid, x, y, 14, COL_TEXT);
  y += 15;
  drawTextCentredY(gfx, FONT_SMALL, "Password: " + apPass, x, y, 12, COL_DIM);
  y += 18;
  gfx->setFont(FONT_SMALL);
  for (const String &line : wrapText(gfx, "2. A setup page opens. If not, go to " + WiFi.softAPIP().toString(), w)) {
    drawTextCentredY(gfx, FONT_SMALL, line, x, y, 12, COL_TEXT);
    y += 12;
  }

  // Footer: the board's ID, or what went wrong with the last attempt.
  gfx->drawFastHLine(0, BOTTOM_ROW_Y - 2, SCREEN_WIDTH, COL_SHADOW);
  String foot = portalMessage.length() ? portalMessage : "Board " + formattedId();
  gfx->setFont(FONT_SMALL);
  foot = fitText(gfx, foot, SCREEN_WIDTH - 10);
  drawTextCentredY(gfx, FONT_SMALL, foot, (SCREEN_WIDTH - textWidth(gfx, foot)) / 2,
                   BOTTOM_ROW_Y, BOTTOM_ROW_HEIGHT, portalMessage.length() ? COL_SEVERE : COL_DIM);
  showScreen();
}

// Setup mode. Never returns: a successful setup restarts the board.
void runSetupPortal() {
  Serial.println("Setup mode");
  setLED("off");
  apSsid = "ESP32-Board-" + boardId.substring(4);
  const char *chars = "abcdefghjkmnpqrstuvwxyz23456789";
  apPass = "";
  for (int i = 0; i < 8; i++) apPass += chars[esp_random() % 31];

  showMessage("Looking for Wi-Fi networks...", ORANGE);
  WiFi.mode(WIFI_STA);
  scanNetworks();
  WiFi.mode(WIFI_AP_STA);
  WiFi.softAP(apSsid.c_str(), apPass.c_str());
  delay(200);

  portalDns = new DNSServer();
  portalDns->start(53, "*", WiFi.softAPIP());
  portal = new WebServer(80);
  portal->on("/", HTTP_GET, sendSetupPage);
  portal->on("/rescan", HTTP_GET, []() { scanNetworks(); redirectToPortal(); });
  portal->on("/status", HTTP_GET, []() {
    const char *s = portalState == P_CONNECTED ? "connected" : portalState == P_CONNECTING ? "connecting"
                  : portalState == P_FAILED ? "failed" : "waiting";
    portal->send(200, "application/json", String("{\"state\":\"") + s + "\"}");
  });
  portal->on("/connect", HTTP_POST, []() {
    pendingSsid = portal->arg("ssid");
    if (pendingSsid.length() == 0) pendingSsid = portal->arg("other");
    pendingSsid.trim();
    pendingPass = portal->arg("pass");
    if (pendingSsid.length() == 0) {
      portalMessage = "Pick a network, or type its name under Other network.";
      redirectToPortal();
      return;
    }
    portalMessage = "";
    portalState = P_CONNECTING;
    connectStartedAt = millis();
    Serial.println("Setup: trying the chosen network");
    showMessage("Connecting to " + pendingSsid + "...", ORANGE);
    WiFi.begin(pendingSsid.c_str(), pendingPass.c_str());
    sendConnectingPage();
  });
  portal->onNotFound(redirectToPortal);
  portal->begin();
  drawSetupScreen();
  Serial.printf("Setup: hotspot %s is up\n", apSsid.c_str());

  while (true) {
    portalDns->processNextRequest();
    portal->handleClient();

    if (portalState == P_CONNECTING) {
      wl_status_t st = WiFi.status();
      if (st == WL_CONNECTED) {
        saveWifi(pendingSsid, pendingPass);
        portalState = P_CONNECTED;
        connectedAt = millis();
        Serial.println("Setup: connected, Wi-Fi saved");
        showMessage("Connected to " + pendingSsid + ". Restarting...", COL_GOOD);
      } else if (st == WL_CONNECT_FAILED || st == WL_NO_SSID_AVAIL || millis() - connectStartedAt > 20000) {
        portalMessage = st == WL_NO_SSID_AVAIL ? "Couldn't find " + pendingSsid + ". Try again."
                                               : "Couldn't connect to " + pendingSsid + ". Check the password and try again.";
        portalState = P_FAILED;
        WiFi.disconnect(false);  // keep the hotspot up
        Serial.println("Setup: connection failed");
        drawSetupScreen();
      }
    } else if (portalState == P_FAILED && millis() - connectStartedAt > 25000) {
      portalState = P_WAITING;  // the page has had time to notice
    } else if (portalState == P_CONNECTED && millis() - connectedAt > 4000) {
      ESP.restart();  // start normally with the saved Wi-Fi
    }
    delay(2);
  }
}

// =====================================================================
//                           PAIRING SCREEN
// =====================================================================
// A board without an owner: the server sends {"code": "W5Q9-7EVF",
// "url": ".../pair?code=W5Q97EVF", "site": ".../pair"}. Scanning the QR
// code (or typing the code at the site) lets someone claim the board.
void showPair(JsonObject p) {
  String code = p["code"] | "";
  String url = p["url"] | "";
  String site = p["site"] | "";
  if (code + url == screenKey) return;  // unchanged: nothing to redraw
  screenKey = code + url;
  Serial.printf("Pairing code: %s\n", code.c_str());

  gfx->fillRect(0, 0, SCREEN_WIDTH, BOTTOM_ROW_Y, WHITE);
  if (url.length()) drawQr(url, 6, 6, 140, false);

  const int x = 150, w = SCREEN_WIDTH - x - 6;
  drawTextCentredY(gfx, FONT_BIG, "Pair this board", x, 6, 20, COL_TEXT);
  gfx->setFont(FONT_SMALL);
  int y = 30;
  for (const String &line : wrapText(gfx, "Scan the code with your phone, or go to " + site + " and enter:", w)) {
    drawTextCentredY(gfx, FONT_SMALL, line, x, y, 12, COL_TEXT);
    y += 12;
  }
  y += 6;
  drawTextCentredY(gfx, FONT_HUGE, code, x, y, 26, COL_TEXT);
  y += 32;
  gfx->setFont(FONT_SMALL);
  for (const String &line : wrapText(gfx, "The code changes every 15 minutes.", w)) {
    drawTextCentredY(gfx, FONT_SMALL, line, x, y, 12, COL_DIM);
    y += 12;
  }
  gfx->drawFastHLine(0, BOTTOM_ROW_Y - 2, SCREEN_WIDTH, COL_SHADOW);
  lastSecondShown = -1;  // footer: the board ID
  showScreen();
}
