// drawing.ino: Drawing shared by every display: themes, the bottom row, small
// canvases and the screenshot upload.
// Part of the board sketch; shared state is declared in board.ino.

// =====================================================================
//                          SHARED DRAWING
// =====================================================================
// The palettes for a dark or light screen. Dark bus and train screens
// look like dot-matrix signs (amber on black); light tube and weather
// screens have pale cards on white. The other way round is the inverse.
void applyTheme(bool dark) {
  darkTheme = dark;
  if (dark) {
    B_BG = BLACK; B_TEXT = ORANGE; B_ROUTE = CYAN; B_DUE = YELLOW; B_LINE = 0x39E7;
    B_DIM = gfx->color565(225, 175, 110); B_LATE = YELLOW; B_CANCEL = RED;
    COL_CARD   = gfx->color565(30, 34, 42);
    COL_SHADOW = gfx->color565(14, 16, 20);
    COL_TEXT   = gfx->color565(235, 238, 242);
    COL_DIM    = gfx->color565(190, 195, 205);
    COL_GOOD   = gfx->color565(30, 180, 85);
    COL_MINOR  = gfx->color565(245, 170, 30);
    COL_SEVERE = gfx->color565(230, 55, 55);
    COL_CLOSED = gfx->color565(125, 125, 125);
    COL_FOOTER = gfx->color565(190, 195, 205);
    W_BG = BLACK;
    W_CARD       = COL_CARD;
    W_SHADOW     = COL_SHADOW;
    W_TEXT       = COL_TEXT;
    W_FOCUS      = gfx->color565(80, 160, 255);
    W_DIM        = COL_DIM;
    W_HIGH       = gfx->color565(255, 140, 60);
    W_LOW        = gfx->color565(100, 165, 255);
    W_RAIN       = gfx->color565(100, 165, 255);
    W_LINE       = gfx->color565(60, 66, 78);
    W_CLOUD      = gfx->color565(160, 168, 182);
    W_CLOUD_DARK = gfx->color565(115, 123, 138);
    W_SNOW       = gfx->color565(160, 200, 245);
  } else {
    B_BG = WHITE; B_TEXT = gfx->color565(20, 22, 28); B_ROUTE = gfx->color565(0, 90, 180);
    B_DUE = gfx->color565(200, 90, 0); B_LINE = gfx->color565(214, 219, 227);
    B_DIM = gfx->color565(80, 85, 95); B_LATE = gfx->color565(200, 115, 0); B_CANCEL = gfx->color565(205, 30, 30);
    COL_CARD   = gfx->color565(238, 241, 245);
    COL_SHADOW = gfx->color565(205, 210, 218);
    COL_TEXT   = gfx->color565(20, 22, 28);
    COL_DIM    = gfx->color565(80, 86, 96);
    COL_GOOD   = gfx->color565(0, 150, 60);
    COL_MINOR  = gfx->color565(245, 160, 0);
    COL_SEVERE = gfx->color565(210, 30, 30);
    COL_CLOSED = gfx->color565(120, 120, 120);
    COL_FOOTER = gfx->color565(70, 75, 85);
    W_BG         = WHITE;
    W_CARD       = gfx->color565(238, 241, 245);
    W_SHADOW     = gfx->color565(205, 210, 218);
    W_TEXT       = gfx->color565(20, 22, 28);
    W_FOCUS      = gfx->color565(0, 120, 230);
    W_DIM        = gfx->color565(80, 86, 96);
    W_HIGH       = gfx->color565(225, 105, 15);
    W_LOW        = gfx->color565(25, 110, 215);
    W_RAIN       = gfx->color565(20, 110, 220);
    W_LINE       = gfx->color565(214, 219, 227);
    W_CLOUD      = gfx->color565(168, 177, 191);
    W_CLOUD_DARK = gfx->color565(105, 113, 126);
    W_SNOW       = gfx->color565(110, 165, 230);
  }
}

// What each display looked like before themes, for a server that
// doesn't send "theme". Pairing is always light.
bool defaultDark(Mode m) { return m == MODE_BUS || m == MODE_TRAIN || m == MODE_NOTE || m == MODE_BINS ||
                            m == MODE_FOOTBALL || m == MODE_COUNTDOWN || m == MODE_CLOCK || m == MODE_CYCLING || m == MODE_F1 || m == MODE_SKY || m == MODE_ISS ||
                            m == MODE_INVEST || m == MODE_RUNNING || m == MODE_FLIGHT || m == MODE_GAME || m == MODE_HEADLINES ||
                            m == MODE_WORLDCLOCK || m == MODE_EXCHANGE; }

uint16_t screenBg() {
  if (currentMode == MODE_NONE || currentMode == MODE_UNKNOWN) return BLACK;  // start-up messages
  if (currentMode == MODE_PAIR) return WHITE;
  if (currentMode == MODE_PHOTO) return BLACK;
  if (currentMode == MODE_TUBE) return darkTheme ? BLACK : WHITE;
  if ((currentMode == MODE_SKY || currentMode == MODE_ISS) && skyRed) return BLACK;
  if (currentMode == MODE_WEATHER || currentMode == MODE_AIR || currentMode == MODE_SKY || currentMode == MODE_ISS ||
      currentMode == MODE_INVEST || currentMode == MODE_RUNNING || currentMode == MODE_FLIGHT ||
      currentMode == MODE_WORLDCLOCK || currentMode == MODE_EXCHANGE) return W_BG;
  return B_BG;
}

uint16_t footerColour() {
  if (currentMode == MODE_NONE || currentMode == MODE_UNKNOWN) return ORANGE;
  if (currentMode == MODE_PAIR) return COL_DIM;
  if (currentMode == MODE_PHOTO) return gfx->color565(190, 190, 190);
  if (currentMode == MODE_TUBE) return COL_FOOTER;
  if ((currentMode == MODE_SKY || currentMode == MODE_ISS) && skyRed) return gfx->color565(175, 40, 28);
  if (currentMode == MODE_WEATHER || currentMode == MODE_AIR || currentMode == MODE_SKY || currentMode == MODE_ISS ||
      currentMode == MODE_INVEST || currentMode == MODE_RUNNING || currentMode == MODE_FLIGHT ||
      currentMode == MODE_WORLDCLOCK || currentMode == MODE_EXCHANGE) return COL_FOOTER;
  return darkTheme ? B_TEXT : B_DIM;
}

void drawBottomRow(int countdown) {
  gfx->fillRect(0, BOTTOM_ROW_Y, SCREEN_WIDTH, BOTTOM_ROW_HEIGHT, screenBg());
  gfx->setFont(FONT_SMALL);
  gfx->setTextSize(1);
  uint16_t colour = footerColour();
  char buf[9];
  struct tm timeinfo;

  if (currentMode == MODE_PAIR) {
    // Pairing screen: just the board's ID, and the offline notice if any.
    String foot = isOffline() ? offlineText() : "Board " + formattedId();
    drawTextCentredY(gfx, FONT_SMALL, foot, (SCREEN_WIDTH - textWidth(gfx, foot)) / 2,
                     BOTTOM_ROW_Y, BOTTOM_ROW_HEIGHT, isOffline() ? COL_SEVERE : colour);
    showScreen();
    return;
  }

  if (currentMode == MODE_PHOTO) {
    // Date taken (left), how long ago or the wake countdown (centre), clock (right).
    drawTextCentredY(gfx, FONT_SMALL, photoTaken, 5, BOTTOM_ROW_Y, BOTTOM_ROW_HEIGHT, colour);
    String mid = photoAgo;
    uint16_t midColour = colour;
    if (isOffline()) {
      mid = offlineText();
      midColour = COL_SEVERE;
    } else if (!scheduledOn && awake()) {
      unsigned long left = (wakeUntil - millis()) / 1000;
      char wbuf[24];
      snprintf(wbuf, sizeof(wbuf), "Screen off in %lu:%02lu", left / 60, left % 60);
      mid = wbuf;
    }
    drawTextCentredY(gfx, FONT_SMALL, mid, (SCREEN_WIDTH - textWidth(gfx, mid)) / 2,
                     BOTTOM_ROW_Y, BOTTOM_ROW_HEIGHT, midColour);
    time_t now = time(nullptr);
    localtime_r(&now, &timeinfo);
    snprintf(buf, sizeof(buf), "%02d:%02d", timeinfo.tm_hour, timeinfo.tm_min);
    drawTextCentredY(gfx, FONT_SMALL, buf, SCREEN_WIDTH - 5 - textWidth(gfx, buf),
                     BOTTOM_ROW_Y, BOTTOM_ROW_HEIGHT, colour);
    showScreen();
    return;
  }

  if (currentMode == MODE_CLOCK) {
    // The clock: redrawn when the minute changes. Below it, only trouble
    // or how long a button wake lasts; otherwise nothing.
    drawClock();
    String foot;
    uint16_t footColour = colour;
    if (isOffline()) {
      foot = offlineText();
      footColour = COL_SEVERE;
    } else if (!scheduledOn && awake()) {
      unsigned long left = (wakeUntil - millis()) / 1000;
      char wbuf[24];
      snprintf(wbuf, sizeof(wbuf), "Screen off in %lu:%02lu", left / 60, left % 60);
      foot = wbuf;
    }
    drawTextCentredY(gfx, FONT_SMALL, foot, (SCREEN_WIDTH - textWidth(gfx, foot)) / 2,
                     BOTTOM_ROW_Y, BOTTOM_ROW_HEIGHT, footColour);
    showScreen();
    return;
  }

  drawTrainClock();  // platform indicator's big clock (train display only)
  drawWorldClock();  // world clocks: redrawn when the minute changes

  // Current time (left)
  time_t now = time(nullptr);
  localtime_r(&now, &timeinfo);
  snprintf(buf, sizeof(buf), "%02d:%02d:%02d", timeinfo.tm_hour, timeinfo.tm_min, timeinfo.tm_sec);
  drawTextCentredY(gfx, FONT_SMALL, buf, 5, BOTTOM_ROW_Y, BOTTOM_ROW_HEIGHT, colour);

  // Countdown (center)
  String cdText = "Update in " + String(countdown) + "s";
  uint16_t cdColour = colour;
  if (isOffline()) {
    // Offline: say so in red instead of the countdown.
    cdText = offlineText();
    cdColour = COL_SEVERE;
  } else if (rotating && currentMode != MODE_NOTE) {
    // Auto-rotating: when the next display comes (and, woken by the
    // button, when the screen goes off).
    long next = max(0L, (long)(rotateAt - millis()) / 1000);
    char rbuf[40];
    if (next >= 60) snprintf(rbuf, sizeof(rbuf), "Next in %ld:%02ld", next / 60, next % 60);
    else snprintf(rbuf, sizeof(rbuf), "Next in %lds", next);
    cdText = rbuf;
    if (!scheduledOn && awake()) {
      unsigned long left = (wakeUntil - millis()) / 1000;
      char wbuf[24];
      snprintf(wbuf, sizeof(wbuf), "  \xC2\xB7  off in %lu:%02lu", left / 60, left % 60);
      cdText += wbuf;
    }
  } else if (!scheduledOn && awake()) {
    // Woken by the button: show when the screen goes off instead.
    unsigned long left = (wakeUntil - millis()) / 1000;
    char wbuf[24];
    snprintf(wbuf, sizeof(wbuf), "Screen off in %lu:%02lu", left / 60, left % 60);
    cdText = wbuf;
  } else if (currentMode == MODE_NOTE) {
    cdText = "Press BOOT to clear";
  } else if ((currentMode == MODE_WEATHER || currentMode == MODE_AIR || currentMode == MODE_SKY || currentMode == MODE_ISS ||
      currentMode == MODE_INVEST || currentMode == MODE_RUNNING || currentMode == MODE_FLIGHT) &&
             weatherTitle.length()) {
    cdText = weatherTitle + "  \xC2\xB7  " + cdText;  // "London · Update in 9s"
  }
  drawTextCentredY(gfx, FONT_SMALL, cdText, (SCREEN_WIDTH - textWidth(gfx, cdText)) / 2,
                   BOTTOM_ROW_Y, BOTTOM_ROW_HEIGHT, cdColour);

  // Last fetch (right)
  if (lastFetchTime != 0) {
    localtime_r(&lastFetchTime, &timeinfo);
    snprintf(buf, sizeof(buf), "%02d:%02d:%02d", timeinfo.tm_hour, timeinfo.tm_min, timeinfo.tm_sec);
    drawTextCentredY(gfx, FONT_SMALL, buf, SCREEN_WIDTH - 5 - textWidth(gfx, buf),
                     BOTTOM_ROW_Y, BOTTOM_ROW_HEIGHT, colour);
  }
  showScreen();
}

// One-off message in the bottom row (e.g. after a button press).
void drawBottomStatus(const String &msg) {
  gfx->fillRect(0, BOTTOM_ROW_Y, SCREEN_WIDTH, BOTTOM_ROW_HEIGHT, screenBg());
  gfx->setFont(FONT_SMALL);
  gfx->setTextSize(1);
  drawTextCentredY(gfx, FONT_SMALL, msg, (SCREEN_WIDTH - textWidth(gfx, msg)) / 2,
                   BOTTOM_ROW_Y, BOTTOM_ROW_HEIGHT, footerColour());
  showScreen();
}

// The picture upside down (for a board mounted the other way up), set on
// the settings page and kept in flash so start-up messages are right too.
// The display's controller turns it: everything still draws as usual, and
// screenshots stay upright.
bool screenFlipped = false;

void loadFlip() {
  Preferences prefs;
  prefs.begin("board", true);
  screenFlipped = prefs.getBool("flip", false);
  prefs.end();
  tft->setRotation(screenFlipped ? 3 : 1);
  if (screenFlipped) Serial.println("Screen: upside down");
}

void setFlip(bool flip) {
  if (flip == screenFlipped) return;
  screenFlipped = flip;
  Preferences prefs;
  prefs.begin("board", false);
  prefs.putBool("flip", flip);
  prefs.end();
  tft->setRotation(flip ? 3 : 1);
  showScreen();  // what's on now, turned
  Serial.printf("Screen: %s\n", flip ? "upside down" : "normal");
}

// A small canvas drawn straight to the display (scrolling text): also
// copy it into the full-screen buffer so screenshots include it.
void flushSub(Arduino_Canvas *c, int x, int y, int w, int h) {
  c->flush();
  gfx->draw16bitRGBBitmap(x, y, c->getFramebuffer(), w, h);
}

// Upload the full-screen buffer (raw RGB565, little-endian) for the live
// preview on the form.
void uploadScreenshot() {
  HTTPClient http;
  http.setTimeout(10000);
  beginRequest(http, serverRoot + "/api/board/preview");
  http.addHeader("Content-Type", "application/octet-stream");
  http.addHeader("X-Screen", screenOn ? "on" : "off");
  if (currentMode == MODE_WIFI) hideWifiCode();  // it holds the password (wificode.ino)
  int code = http.POST((uint8_t *)gfx->getFramebuffer(), SCREEN_WIDTH * 170 * 2);
  if (currentMode == MODE_WIFI) drawWifiCode();  // only in the buffer: the screen never changed
  http.end();
  Serial.print("Screenshot upload: ");
  Serial.println(code);
}
