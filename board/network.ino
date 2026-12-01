// network.ino: Talking to the server: check-ins (GET /display), the button
// actions, the offline notice and the LED.
// Part of the board sketch; shared state is declared in board.ino.

// =====================================================================
//                               NETWORK
// =====================================================================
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
    http.begin(url);
    int code = post ? http.POST("") : http.GET();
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
  drawBottomStatus("Switching display...");
  String ignored;
  if (!httpRequest(nextModeUrl, true, ignored)) {
    drawBottomStatus("Couldn't reach the server");
    delay(1500);
  }
  fetchAndDisplay();
  lastSecondShown = -1;
}

void fetchAndDisplay() {
  nextFetchAt = millis() + REFRESH_MS;

  String payload;
  String url = awake() ? displayUrl + "?wake=1" : displayUrl;
  if (!httpRequest(url, false, payload)) {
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

  wakeMinutes = doc["wake_minutes"] | wakeMinutes;
  scheduledOn = String(doc["screen"] | "on") == "on";
  bool wantScreenshot = doc["screenshot"] | false;
  if (!scheduledOn && !awake()) {
    if (screenOn) screenOff();
    if (wantScreenshot) uploadScreenshot();  // what it last showed
    return;
  }
  if (!screenOn) screenOnNow();

  if (!doc["items"].is<JsonArray>()) {
    if (!haveData) showMessage("Unexpected reply from server", RED);
    return;
  }

  String modeName = doc["mode"] | "bus";
  Mode mode = MODE_UNKNOWN;
  if (modeName == "bus") mode = MODE_BUS;
  else if (modeName == "tube") mode = MODE_TUBE;
  else if (modeName == "weather") mode = MODE_WEATHER;
  else if (modeName == "photo") mode = MODE_PHOTO;

  bool switched = mode != currentMode || (mode == MODE_UNKNOWN && modeName != unknownModeName);
  if (switched) {
    Serial.print("Mode: ");
    Serial.println(modeName);
    currentMode = mode;
    unknownModeName = modeName;
    gfx->fillScreen(screenBg());
    lastSecondShown = -1;  // redraw the bottom row in the new colours
    previousBusCount = 0;
    lineCount = 0;
    tubeLayout = 0;
    singleKey = "";
    weatherKey = "";
    photoId = "";
  }

  JsonArray items = doc["items"].as<JsonArray>();
  if (mode == MODE_TUBE) showTube(items);
  else if (mode == MODE_BUS) showBuses(items, switched);
  else if (mode == MODE_WEATHER) showWeather(items, doc["title"] | "");
  else if (mode == MODE_PHOTO) showPhoto(items);
  else if (switched) showMessage("\"" + modeName + "\" needs a firmware update", ORANGE);

  setLED(doc["led"] | "");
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
    Serial.println(offlineText());
    setLED("off");
  }
  if (isOffline()) lastSecondShown = -1;  // redraw the bottom row now
}

// The server decides the colour; see the LED settings on the web form.
void setLED(const String &name) {
  uint32_t colour;
  if (name == "green")      colour = strip.Color(0, 255, 0);
  else if (name == "amber") colour = strip.Color(255, 165, 0);
  else if (name == "red")   colour = strip.Color(255, 0, 0);
  else if (name == "blue")  colour = strip.Color(0, 90, 255);
  else if (name == "off")   colour = strip.Color(0, 0, 0);
  else return;  // unknown: leave as is
  strip.fill(colour);
  strip.show();
}
