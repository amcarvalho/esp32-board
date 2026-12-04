// drawing.ino: Drawing shared by every display: themes, the bottom row, small
// canvases and the screenshot upload.
// Part of the board sketch; shared state is declared in board.ino.

// =====================================================================
//                          SHARED DRAWING
// =====================================================================
// Bus and train: black. Tube and weather: white.
uint16_t screenBg() {
  if (currentMode == MODE_PAIR) return WHITE;
  if (currentMode == MODE_PHOTO) return BLACK;
  if (currentMode == MODE_TUBE) return WHITE;
  if (currentMode == MODE_WEATHER) return W_BG;
  return BLACK;
}

uint16_t footerColour() {
  if (currentMode == MODE_PAIR) return COL_DIM;
  if (currentMode == MODE_PHOTO) return gfx->color565(190, 190, 190);
  if (currentMode == MODE_TUBE) return COL_FOOTER;
  if (currentMode == MODE_WEATHER) return COL_FOOTER;
  return ORANGE;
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

  drawTrainClock();  // platform indicator's big clock (train display only)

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
  } else if (!scheduledOn && awake()) {
    // Woken by the button: show when the screen goes off instead.
    unsigned long left = (wakeUntil - millis()) / 1000;
    char wbuf[24];
    snprintf(wbuf, sizeof(wbuf), "Screen off in %lu:%02lu", left / 60, left % 60);
    cdText = wbuf;
  } else if (currentMode == MODE_WEATHER && weatherTitle.length()) {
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
  int code = http.POST((uint8_t *)gfx->getFramebuffer(), SCREEN_WIDTH * 170 * 2);
  http.end();
  Serial.print("Screenshot upload: ");
  Serial.println(code);
}
