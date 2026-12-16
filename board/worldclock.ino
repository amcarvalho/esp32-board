// worldclock.ino: World clocks: the time in up to four cities, one per
// row: a sun or moon for day or night, the city, how far it is from UK
// time (and "Tomorrow" / "Yesterday" when its date differs), and the time
// in big digits. The board keeps the time; the server sends each city's
// offset from UTC (so daylight saving changes come from the server) and
// its sunrise and sunset, which choose the sun or the moon.
// Redrawn when the minute changes (drawWorldClock() runs every second).
// Part of the board sketch; shared state is declared in board.ino.

// =====================================================================
//                            WORLD CLOCKS
// =====================================================================
const int WC_MAX = 4;
const int WC_PAD = 12;
String wcNames[WC_MAX], wcDiffs[WC_MAX];
int wcOffsets[WC_MAX];
int wcRise[WC_MAX], wcSet[WC_MAX];  // minutes after midnight there
int wcCount = 0;
bool wcTwelve = false;
String wcSetKey;  // the cities and settings: a change redraws at once

void showWorldClock(JsonObject doc) {
  String k = jsonKey(doc, {"items", "hours", "theme"});
  if (k != wcSetKey) {
    wcSetKey = k;
    screenKey = "";
  }
  wcCount = 0;
  for (JsonObject c : doc["items"].as<JsonArray>()) {
    if (wcCount >= WC_MAX) break;
    wcNames[wcCount] = c["name"] | "";
    wcOffsets[wcCount] = c["offset"] | 0;
    wcDiffs[wcCount] = c["diff"] | "";
    wcRise[wcCount] = clockMinutes(c["sunrise"] | "07:00");  // a server that doesn't send them
    wcSet[wcCount] = clockMinutes(c["sunset"] | "19:00");
    wcCount++;
  }
  wcTwelve = (doc["hours"] | 24) == 12;
  drawWorldClock();
}

// A sun (rays round it) or a crescent moon, radius r, centred on (cx, cy).
void drawWcSky(int cx, int cy, int r, bool day) {
  if (day) {
    uint16_t sun = gfx->color565(255, 195, 40);
    gfx->fillCircle(cx, cy, r - 3, sun);
    for (int i = 0; i < 8; i++) {
      float a = i * PI / 4;
      gfx->drawLine(cx + cos(a) * (r - 1), cy + sin(a) * (r - 1), cx + cos(a) * (r + 2), cy + sin(a) * (r + 2), sun);
    }
  } else {
    uint16_t moon = darkTheme ? gfx->color565(215, 222, 240) : gfx->color565(110, 125, 170);
    gfx->fillCircle(cx, cy, r - 1, moon);
    gfx->fillCircle(cx + r / 2, cy - r / 3, r - 2, W_BG);
  }
}

void drawWorldClock() {
  if (currentMode != MODE_WORLDCLOCK) return;
  time_t now = time(nullptr);
  struct tm uk;
  localtime_r(&now, &uk);
  if (uk.tm_year < 120) {  // no time from NTP yet
    if (screenKey != "-") {
      screenKey = "-";
      showMessage("Setting the clock...", W_TEXT);
    }
    return;
  }
  String key = wcSetKey + String((long)(now / 60));
  if (key == screenKey) return;
  screenKey = key;

  gfx->fillRect(0, 0, SCREEN_WIDTH, BOTTOM_ROW_Y, W_BG);
  if (!wcCount) {
    showMessage("Pick the cities on the settings page", W_TEXT);
    return;
  }
  const int top = 2, rowH = (BOTTOM_ROW_Y - top - 2) / wcCount;
  // The biggest digits that suit the rows (digits-only fonts: the size is the height).
  const uint8_t *timeFont = wcCount == 1 ? FONT_X_TIME : wcCount == 2 ? FONT_COUNT : wcCount == 3 ? FONT_WC_32 : FONT_WC_24;
  const int digitH = wcCount == 1 ? 58 : wcCount == 2 ? 42 : wcCount == 3 ? 32 : 24;
  const uint8_t *nameFont = wcCount <= 3 ? FONT_NOTE_M : FONT_NOTE_S;
  const int nameH = wcCount <= 3 ? 15 : 13;
  int ukDay = (uk.tm_year + 1900) * 400 + uk.tm_yday;
  for (int i = 0; i < wcCount; i++) {
    int y = top + i * rowH;
    if (i) gfx->drawFastHLine(WC_PAD, y, SCREEN_WIDTH - 2 * WC_PAD, W_LINE);
    time_t t = now + (time_t)wcOffsets[i] * 60;
    struct tm c;
    gmtime_r(&t, &c);
    int mins = c.tm_hour * 60 + c.tm_min;
    bool day = mins >= wcRise[i] && mins < wcSet[i];
    int r = min(10, rowH / 4);
    drawWcSky(WC_PAD + 10, y + rowH / 2, r, day);

    // The time, right-aligned on a baseline that centres the digits.
    char hhmm[6];
    const char *ampm = "";
    if (wcTwelve) {
      int h = c.tm_hour % 12;
      snprintf(hhmm, sizeof hhmm, "%d:%02d", h == 0 ? 12 : h, c.tm_min);
      ampm = c.tm_hour < 12 ? "am" : "pm";
    } else {
      snprintf(hhmm, sizeof hhmm, "%02d:%02d", c.tm_hour, c.tm_min);
    }
    gfx->setTextSize(1);
    gfx->setFont(FONT_PILL);
    int ampmW = *ampm ? textWidth(gfx, ampm) + 4 : 0;
    gfx->setFont(timeFont);
    int timeW = textWidth(gfx, hhmm);
    int base = y + (rowH + digitH) / 2;
    int tx = SCREEN_WIDTH - WC_PAD - ampmW - timeW;
    gfx->setTextColor(W_TEXT);
    gfx->setCursor(tx, base);
    gfx->print(hhmm);
    if (*ampm) {
      gfx->setFont(FONT_PILL);
      gfx->setTextColor(W_DIM);
      gfx->setCursor(SCREEN_WIDTH - WC_PAD - ampmW + 4, base);
      gfx->print(ampm);
    }

    // The city, and under it how far from the UK (and the day, if not today's).
    String sub = wcDiffs[i];
    int cDay = (c.tm_year + 1900) * 400 + c.tm_yday;
    if (cDay > ukDay) sub += "  \xC2\xB7  Tomorrow";
    else if (cDay < ukDay) sub += "  \xC2\xB7  Yesterday";
    int nx = WC_PAD + 28, nw = tx - 8 - nx;
    const int subH = 10, gap = 4;
    int by = y + (rowH - nameH - gap - subH) / 2;
    gfx->setFont(nameFont);
    drawTextCentredY(gfx, nameFont, fitText(gfx, wcNames[i], nw), nx, by, nameH, W_TEXT);
    gfx->setFont(FONT_SMALL);
    drawTextCentredY(gfx, FONT_SMALL, fitText(gfx, sub, nw), nx, by + nameH + gap, subH, W_DIM);
  }
}
