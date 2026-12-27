// network.ino: Talking to the server: check-ins (GET /api/board/display), the button
// actions, the offline notice and the LED.
// Part of the board sketch; shared state is declared in board.ino.

// =====================================================================
//                               NETWORK
// =====================================================================
// ---------- server addresses ----------
// "http://192.168.1.78:8008/buses" -> "http://192.168.1.78:8008"
String rootOf(const String &url) {
  int start = url.indexOf("://");
  int slash = url.indexOf('/', start < 0 ? 0 : start + 3);
  return slash < 0 ? url : url.substring(0, slash);
}

// Start an HTTP(S) request. HTTPS is checked against the core's built-in
// CA bundle; every request says which address the board is using.
void beginRequest(HTTPClient &http, const String &url) {
  if (url.startsWith("https://")) presencePause();  // TLS needs the memory Bluetooth holds
  http.begin(url);
  if (url.startsWith("https://")) http.useBuiltinCACertBundle();
  http.addHeader("X-Board-Via", usingPublic ? "public" : "home");
  http.addHeader("X-Board-Id", boardId);
  http.addHeader("Authorization", "Bearer " + boardSecret);  // proves it's really this board
  http.addHeader("X-Firmware", FW_VERSION);
  if (otaFailed.length()) http.addHeader("X-Firmware-Failed", otaFailed);
  http.addHeader("X-Board-Health", healthText());
}

// Wi-Fi signal, free memory, uptime and why it last restarted, for the
// admin page: "rssi=-58;heap=141000;up=3600;reset=power".
String healthText() {
  return "rssi=" + String(WiFi.RSSI()) + ";heap=" + String(ESP.getFreeHeap()) +
         ";up=" + String(millis() / 1000) + ";reset=" + resetReason;
}

const char *resetReasonText() {
  switch (esp_reset_reason()) {
    case ESP_RST_POWERON:  return "power";
    case ESP_RST_SW:       return "restart";   // updates, Wi-Fi changes
    case ESP_RST_PANIC:    return "crash";
    case ESP_RST_INT_WDT:
    case ESP_RST_TASK_WDT:
    case ESP_RST_WDT:      return "watchdog";
    case ESP_RST_BROWNOUT: return "brownout";  // the power supply dipped
    case ESP_RST_DEEPSLEEP: return "sleep";
    case ESP_RST_USB:      return "usb";       // flashed (or reset) over USB
    default:               return "other";
  }
}

// Quick reachability check: GET <root>/health within a couple of seconds.
bool serverAnswers(const String &root) {
  if (root.length() == 0 || WiFi.status() != WL_CONNECTED) return false;
  HTTPClient http;
  http.setConnectTimeout(2000);
  http.setTimeout(3000);
  beginRequest(http, root + "/health");
  int code = http.GET();
  http.end();
  return code == HTTP_CODE_OK;
}

void useServer(bool usePublic, const char *why) {
  usingPublic = usePublic;
  serverRoot = usePublic ? publicRoot : homeRoot;
  lastHomeCheck = millis();
  Serial.printf("Server: %s (%s)\n", usePublic ? "public address" : "home network", why);
}

// On start-up: home if it answers, else the public address, else stay on
// home and let the offline notice show.
void chooseServer() {
  if (serverAnswers(homeRoot)) useServer(false, "answers");
  else if (serverAnswers(publicRoot)) useServer(true, "home network not reachable");
  else useServer(false, "nothing answers yet");
}

// The address in use stopped answering: try the other one.
bool switchServer() {
  if (publicRoot.length() == 0) return false;
  String other = usingPublic ? homeRoot : publicRoot;
  if (!serverAnswers(other)) return false;
  useServer(!usingPublic, "the other address stopped answering");
  return true;
}

// Tell the server this board's ID and secret (POST /api/board/register).
// Done at start-up and again whenever the server says it doesn't know
// the board. Safe to repeat: the server answers "ok" for a known board.
bool registerBoard() {
  if (WiFi.status() != WL_CONNECTED) return false;
  HTTPClient http;
  http.setTimeout(5000);
  beginRequest(http, serverRoot + "/api/board/register");
  http.addHeader("Content-Type", "application/json");
  int code = http.POST("{\"id\":\"" + boardId + "\",\"secret\":\"" + boardSecret + "\"}");
  http.end();
  Serial.printf("Register: %d\n", code);
  if (code == 200 || code == 201) {
    registered = true;
  } else if (code == 403) {
    showMessage("Another board already uses ID " + formattedId(), RED);
  }
  return registered;
}

bool httpRequest(const String &url, bool post, String &payload) {
  // Offline: one quick attempt, so the loop (and BOOT) stays responsive.
  const int maxRetries = isOffline() ? 1 : 3;
  for (int attempt = 1; attempt <= maxRetries; attempt++) {
    if (WiFi.status() != WL_CONNECTED) {
      WiFi.reconnect();
      delay(500);
    }

    HTTPClient http;
    http.setTimeout(5000);
    beginRequest(http, url);
    int code = post ? http.POST("") : http.GET();
    lastHttpCode = code;
    if (code == HTTP_CODE_UNAUTHORIZED) {
      registered = false;  // the server doesn't know this board (any more): register again
      http.end();
      return false;
    }
    if (code == HTTP_CODE_OK) {
      payload = http.getString();
      http.end();
      return true;
    }
    http.end();
    delay(300);
  }
  return false;
}

void nextDisplay() {
  Serial.println("Button: next display");
  drawBottomStatus(currentMode == MODE_NOTE ? "Clearing the note..." : currentMode == MODE_GAME ? "Next game..." : "Switching display...");
  String ignored;
  if (!httpRequest(serverRoot + "/api/board/mode/next", true, ignored)) {
    drawBottomStatus("Couldn't reach the server");
    delay(1500);
  }
  fetchAndDisplay();
  lastSecondShown = -1;
}

void fetchAndDisplay() {
  nextFetchAt = millis() + REFRESH_MS;

  if (!registered && !registerBoard()) {
    noteFailure();
    if (!haveData && screenOn) showMessage("Can't reach the server", RED);
    return;
  }

  String payload;
  String url = serverRoot + "/api/board/display?" + (awake() ? "wake=1&" : "") + presenceQuery();
  if (!httpRequest(url, false, payload)) {
    if (!registered) {
      // 401: the server doesn't know this board (deleted on the admin page).
      // Register again in a moment; it comes back unpaired.
      nextFetchAt = millis() + 2000;
      return;
    }
    // Keep the last good screen; the bottom row says it's out of date.
    noteFailure();
    if (!haveData && screenOn) showMessage("Can't reach the server", RED);
    return;
  }

  JsonDocument doc;
  if (deserializeJson(doc, payload)) {
    noteFailure();
    if (!haveData && screenOn) showMessage("Unexpected reply from server", RED);
    return;
  }
  if (isOffline()) {
    Serial.println("Back online");
    lastSecondShown = -1;  // bottom row back to normal
  }
  failedFetches = 0;
  otaCheckedIn();  // a new update proved it can reach the server
  if (doc["reset"] | false) factoryReset(false);  // asked for on the admin page; doesn't return
  if (doc["flip"].is<bool>()) setFlip(doc["flip"].as<bool>());  // the picture upside down
  if (doc["update"].is<JsonObject>()) installUpdate(doc["update"]);  // restarts if it works

  // Phone nearby (presence.ino): how strong is near, pairing, forgetting.
  if (doc["phone_rssi"].is<int>()) presenceThreshold(doc["phone_rssi"].as<int>());
  if (doc["phone_forget"] | false) presenceForget();
  int pairFor = doc["phone_pair"] | 0;
  if (pairFor > 0) {
    presencePair(pairFor);
    wakeUntil = millis() + (unsigned long)pairFor * 1000UL;  // the screen shows how
  }

  wakeMinutes = doc["wake_minutes"] | wakeMinutes;
  scheduledOn = String(doc["screen"] | "on") == "on";
  bool wantScreenshot = doc["screenshot"] | false;
  if (!scheduledOn && !awake()) {
    if (screenOn) screenOff();
    if (wantScreenshot) uploadScreenshot();  // what it last showed
    return;
  }
  if (!screenOn) screenOnNow();
  if (presencePairing()) {  // pairing a phone: the steps until it's done
    showPairingPhone();
    return;
  }

  if (!doc["items"].is<JsonArray>()) {
    if (!haveData) showMessage("Unexpected reply from server", RED);
    return;
  }

  String modeName = doc["mode"] | "bus";
  Mode mode = MODE_UNKNOWN;
  if (modeName == "bus") mode = MODE_BUS;
  else if (modeName == "tube") mode = MODE_TUBE;
  else if (modeName == "train") mode = MODE_TRAIN;
  else if (modeName == "weather") mode = MODE_WEATHER;
  else if (modeName == "air") mode = MODE_AIR;
  else if (modeName == "sky") mode = MODE_SKY;
  else if (modeName == "iss") mode = MODE_ISS;
  else if (modeName == "invest") mode = MODE_INVEST;
  else if (modeName == "running") mode = MODE_RUNNING;
  else if (modeName == "flight") mode = MODE_FLIGHT;
  else if (modeName == "photo") mode = MODE_PHOTO;
  else if (modeName == "pair") mode = MODE_PAIR;
  else if (modeName == "note") mode = MODE_NOTE;
  else if (modeName == "bins") mode = MODE_BINS;
  else if (modeName == "football") mode = MODE_FOOTBALL;
  else if (modeName == "countdown") mode = MODE_COUNTDOWN;
  else if (modeName == "history") mode = MODE_HISTORY;
  else if (modeName == "headlines") mode = MODE_HEADLINES;
  else if (modeName == "clock") mode = MODE_CLOCK;
  else if (modeName == "worldclock") mode = MODE_WORLDCLOCK;
  else if (modeName == "exchange") mode = MODE_EXCHANGE;
  else if (modeName == "wifi") mode = MODE_WIFI;
  else if (modeName == "cycling") mode = MODE_CYCLING;
  else if (modeName == "f1") mode = MODE_F1;
  else if (modeName == "riddle") mode = MODE_RIDDLE;
  else if (modeName == "game") mode = MODE_GAME;

  // Dark or light screen (older servers don't say: each display's usual look).
  String themeName = doc["theme"] | "";
  bool dark = mode == MODE_PAIR ? false : themeName.length() ? themeName == "dark" : defaultDark(mode);

  bool switched = mode != currentMode || dark != darkTheme ||
                  (mode == MODE_UNKNOWN && modeName != unknownModeName);
  if (switched) {
    applyTheme(dark);
    Serial.print("Mode: ");
    Serial.println(modeName);
    currentMode = mode;
    unknownModeName = modeName;
    gfx->fillScreen(screenBg());
    lastSecondShown = -1;  // redraw the bottom row in the new colours
    previousBusCount = 0;
    lineCount = 0;
    tubeLayout = 0;
    screenKey = "";  // the new display draws afresh
    photoId = "";
  }

  JsonArray items = doc["items"].as<JsonArray>();
  if (mode == MODE_TUBE) showTube(items);
  else if (mode == MODE_BUS) showBuses(items, switched);
  else if (mode == MODE_TRAIN) showTrains(items, doc["layout"] | "board", doc["title"] | "",
                                          doc["platform"] | "", doc["note"] | "");
  else if (mode == MODE_WEATHER) {
    weatherOther = (const char *)(doc["other"] | "");
    showWeather(items, doc["title"] | "");
  }
  else if (mode == MODE_AIR) showAir(doc.as<JsonObject>());
  else if (mode == MODE_SKY) showSky(doc.as<JsonObject>());
  else if (mode == MODE_ISS) showIss(doc.as<JsonObject>());
  else if (mode == MODE_INVEST) showInvest(doc.as<JsonObject>());
  else if (mode == MODE_RUNNING) showRunning(doc.as<JsonObject>());
  else if (mode == MODE_FLIGHT) showFlight(doc.as<JsonObject>());
  else if (mode == MODE_PHOTO) showPhoto(items);
  else if (mode == MODE_PAIR) showPair(doc["pair"]);
  else if (mode == MODE_NOTE) showNote(doc["message"]);
  else if (mode == MODE_FOOTBALL && String(doc["layout"] | "") == "table") showFootballTable(doc.as<JsonObject>());
  else if (mode == MODE_FOOTBALL && String(doc["layout"] | "") == "stats") showFootballStats(doc.as<JsonObject>());
  else if (mode == MODE_FOOTBALL) showFootball(items, doc["layout"] | "one", doc["note"] | "",
                                                doc["logo_size"] | 0);
  else if (mode == MODE_COUNTDOWN) showCountdown(items, doc["note"] | "");
  else if (mode == MODE_HISTORY) showHistory(items, doc["title"] | "", doc["note"] | "");
  else if (mode == MODE_HEADLINES) showHeadlines(items, doc["title"] | "", doc["position"] | "", doc["note"] | "");
  else if (mode == MODE_CYCLING) showCycling(doc.as<JsonObject>());
  else if (mode == MODE_F1) showF1(doc.as<JsonObject>());
  else if (mode == MODE_GAME) showGames(doc.as<JsonObject>());
  else if (mode == MODE_RIDDLE) showRiddle(items, doc["title"] | "", doc["hint"] | "");
  else if (mode == MODE_CLOCK) showClock(doc["hours"] | 24, doc["date"] | true, doc["face"] | "digits",
                                         doc["quip"] | "", doc["sunrise"] | "", doc["sunset"] | "",
                                         doc["weather"]);
  else if (mode == MODE_WORLDCLOCK) showWorldClock(doc.as<JsonObject>());
  else if (mode == MODE_EXCHANGE) showExchange(doc.as<JsonObject>());
  else if (mode == MODE_WIFI) showWifiCode(doc.as<JsonObject>());
  else if (mode == MODE_BINS) showBins(items, doc["title"] | "", doc["date"] | "", doc["next"] | "", doc["note"] | "");
  else if (switched) showMessage("\"" + modeName + "\" needs a firmware update", ORANGE);

  setLED(doc["led"] | "");
  // A goal in a match on the football display (either side): flash the
  // LEDs in the scoring club's colour for a few seconds.
  String scored = doc["goal"] | "";
  if (scored.length() == 7 && scored[0] == '#') {
    long v = strtol(scored.c_str() + 1, nullptr, 16);
    goalColour = strip.Color((v >> 16) & 0xFF, (v >> 8) & 0xFF, v & 0xFF);
    goalUntil = millis() + GOAL_FLASH_MS;
    Serial.println("Goal!");
  }
  // Auto-rotate: check in again right when the next display is due.
  int rotateIn = doc["rotate_in"] | 0;
  rotating = rotateIn > 0;
  if (rotating) {
    rotateAt = millis() + (unsigned long)rotateIn * 1000UL + 300;  // just after the switch
    if ((long)(nextFetchAt - rotateAt) > 0) nextFetchAt = rotateAt;
  }
  // Only the clock and the night sky dim the screen.
  setBacklight(mode == MODE_CLOCK || mode == MODE_SKY ? constrain((int)(doc["brightness"] | 100), 1, 100) : 100);
  showScreen();

  haveData = true;
  lastFetchTime = time(nullptr);
  if (wantScreenshot) uploadScreenshot();
}

// A check-in failed. After OFFLINE_AFTER in a row: offline notice in the
// bottom row and LED off (its colour would be stale).
void noteFailure() {
  if (failedFetches == 0) firstFailureAt = time(nullptr);
  failedFetches++;
  offlineNoWifi = WiFi.status() != WL_CONNECTED;
  if (failedFetches == OFFLINE_AFTER) {
    // Before declaring offline, try the other address (home <-> public).
    if (switchServer()) {
      failedFetches = 0;
      nextFetchAt = millis();  // check in again straight away
      return;
    }
    Serial.println(offlineText());
    setLED("off");
  }
  if (isOffline()) lastSecondShown = -1;  // redraw the bottom row now
}

// The server decides the colour; see the LED settings on the web form.
void setLED(const String &name) {
  ledName = name;
  if (goalUntil) return;  // flashing for a goal: back to this after
  if (name == "note") {  // blinks (in loop())
    if (!ledFlash) ledFlashAt = 0;
    ledFlash = true;
    return;
  }
  uint32_t colour;
  if (name.length() == 7 && name[0] == '#') {  // any colour, e.g. a bin's
    long v = strtol(name.c_str() + 1, nullptr, 16);
    colour = strip.Color((v >> 16) & 0xFF, (v >> 8) & 0xFF, v & 0xFF);
  }
  else if (name == "green") colour = strip.Color(0, 255, 0);
  else if (name == "amber") colour = strip.Color(255, 165, 0);
  else if (name == "red")   colour = strip.Color(255, 0, 0);
  else if (name == "blue")  colour = strip.Color(0, 90, 255);
  else if (name == "off")   colour = strip.Color(0, 0, 0);
  else return;  // unknown: leave as is
  ledFlash = false;
  strip.fill(colour);
  strip.show();
}
