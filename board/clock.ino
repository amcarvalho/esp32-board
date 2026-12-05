// clock.ino: the clock display, from the board's own clock (NTP). Two faces:
// - digits: big gradient digits, the date, a bar filling up over the minute
//   (redrawn every second: the colon blinks);
// - words: "almost half past / one" in serif type, a line for the time of
//   day from the server, and the sun (or moon) along an arc from sunrise to
//   sunset (or back), with the date under it;
// - weather: the time and date, today's weather icon (a moon after dark),
//   the temperature now with the high and low, and a card with the summary.
// The server says which face, 24/12-hour, the date, and the brightness.
// Part of the board sketch; shared state is declared in board.ino.

// =====================================================================
//                               CLOCK
// =====================================================================
const char *const CLOCK_DAYS[] = {"Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"};
const char *const CLOCK_MONTHS[] = {"January", "February", "March", "April", "May", "June", "July",
                                    "August", "September", "October", "November", "December"};
const int CLOCK_GAP = 12;     // between the digits and the date
const int CLOCK_DATE_H = 24;
const int CLOCK_BAR_GAP = 10; // between the date and the seconds bar
const int CLOCK_BAR_H = 3;
const int CLOCK_BAR_W = 200;

void showClock(int hours, bool date, const String &face, const String &quip,
               const String &sunrise, const String &sunset, JsonObject wx) {
  int h = hours == 12 ? 12 : 24;
  bool words = face == "words";
  bool weather = face == "weather";
  String wk;
  if (!wx.isNull()) {
    wxHasNow = !wx["now"].isNull();
    wxNow = wx["now"] | 0;
    wxHigh = wx["high"] | 0;
    wxLow = wx["low"] | 0;
    wxRain = wx["rain"] | 0;
    wxIcon = wx["icon"] | "cloud";
    wxSummary = wx["summary"] | "";
    wxNight = wx["night"] | false;
    wk = String(wxNow) + wxHasNow + wxHigh + wxLow + wxRain + wxIcon + wxSummary + wxNight;
  }
  if (wk != wxKey || weather != clockWeather) clockKey = "";
  wxKey = wk;
  clockWeather = weather;
  int rise = clockMinutes(sunrise), set = clockMinutes(sunset);
  if (h != clockHours || date != clockDate || words != clockWords || quip != clockQuip ||
      rise != sunriseMin || set != sunsetMin)
    clockKey = "";  // settings changed: redraw
  clockHours = h;
  clockDate = date;
  clockWords = words;
  clockQuip = quip;
  sunriseMin = rise;
  sunsetMin = set;
  drawClock();
}

// "07:48" -> 468, or -1.
int clockMinutes(const String &hhmm) {
  if (hhmm.length() != 5 || hhmm[2] != ':') return -1;
  return hhmm.substring(0, 2).toInt() * 60 + hhmm.substring(3).toInt();
}

// Colours along the digits' height: (r, g, b) at the top and bottom.
void clockGradient(uint8_t top[3], uint8_t bottom[3]) {
  const uint8_t dt[3] = {255, 214, 90}, db[3] = {255, 96, 24};   // gold to ember
  const uint8_t lt[3] = {40, 120, 230}, lb[3] = {30, 30, 110};   // sky to navy
  memcpy(top, darkTheme ? dt : lt, 3);
  memcpy(bottom, darkTheme ? db : lb, 3);
}

// Draws the clock if anything on it changed: the minute, the colon (it
// blinks every second), the seconds bar or the date.
void drawClock() {
  time_t now = time(nullptr);
  struct tm t;
  localtime_r(&now, &t);
  if (t.tm_year < 120) {  // no time from NTP yet
    if (clockKey != "-") {
      clockKey = "-";
      showMessage("Setting the clock...", B_TEXT);
    }
    return;
  }
  if (clockWords) {
    drawWordsClock(t);
    return;
  }
  if (clockWeather) {
    drawWeatherClock(t);
    return;
  }
  char hh[3], mm[3];
  const char *ampm = "";
  if (clockHours == 12) {
    int h = t.tm_hour % 12;
    snprintf(hh, sizeof(hh), "%d", h == 0 ? 12 : h);
    ampm = t.tm_hour < 12 ? "am" : "pm";
  } else {
    snprintf(hh, sizeof(hh), "%02d", t.tm_hour);
  }
  snprintf(mm, sizeof(mm), "%02d", t.tm_min);
  String digits = String(hh) + ":" + mm;
  String key = digits + ampm + String(t.tm_sec) + (clockDate ? "|" + String(t.tm_yday) : "");
  if (key == clockKey) return;
  clockKey = key;

  gfx->fillRect(0, 0, SCREEN_WIDTH, BOTTOM_ROW_Y, B_BG);
  gfx->setTextSize(1);
  gfx->setTextWrap(false);
  gfx->setFont(FONT_HUGE);
  int ampmW = *ampm ? textWidth(gfx, ampm) + 6 : 0;
  // The biggest digits that fit across.
  gfx->setFont(FONT_CLOCK);
  if (textWidth(gfx, digits) + ampmW > SCREEN_WIDTH - 16) gfx->setFont(FONT_CLOCK_SM);
  // Measure the ink, not the advance: x1 is the first glyph's left bearing.
  int16_t x1, y1;
  uint16_t bw, bh;
  gfx->getTextBounds(digits, 0, 0, &x1, &y1, &bw, &bh);
  int w = bw, left = x1;
  // Digits-only font: measure a digit for the height (no capital H).
  gfx->getTextBounds("0", 0, 0, &x1, &y1, &bw, &bh);
  int total = bh + (clockDate ? CLOCK_GAP + CLOCK_DATE_H : 0) + CLOCK_BAR_GAP + CLOCK_BAR_H;
  int top = (BOTTOM_ROW_Y - total) / 2;
  int x = (SCREEN_WIDTH - w - ampmW) / 2 - left;
  int base = top + bh;

  // The digits in one colour, then recoloured row by row: a gradient.
  const uint16_t ink = B_TEXT;
  gfx->setTextColor(ink);
  gfx->setCursor(x, base);
  gfx->print(hh);
  int colonX = gfx->getCursorX();
  gfx->print(":");
  int colonEnd = gfx->getCursorX();
  gfx->print(mm);
  uint8_t ct[3], cb[3];
  clockGradient(ct, cb);
  uint16_t *fb = gfx->getFramebuffer();
  int x0 = max(0, x + left), x9 = min(SCREEN_WIDTH, x + left + w);
  for (int y = max(0, top - 2); y <= min(BOTTOM_ROW_Y - 1, base + 2); y++) {
    int f = constrain((y - top) * 256 / max(1, (int)bh), 0, 256);
    uint16_t c = gfx->color565(ct[0] + (cb[0] - ct[0]) * f / 256, ct[1] + (cb[1] - ct[1]) * f / 256,
                               ct[2] + (cb[2] - ct[2]) * f / 256);
    uint16_t *row = fb + y * SCREEN_WIDTH;
    for (int i = x0; i < x9; i++)
      if (row[i] == ink) row[i] = c;
  }
  if (t.tm_sec % 2) gfx->fillRect(colonX, top - 2, colonEnd - colonX, bh + 4, B_BG);  // the colon blinks
  uint16_t accent = gfx->color565(cb[0], cb[1], cb[2]);
  if (*ampm) {
    gfx->setFont(FONT_HUGE);
    gfx->setTextColor(accent);
    gfx->setCursor(x + left + w + 6, base);
    gfx->print(ampm);
  }

  int y = base;
  if (clockDate) {
    // SATURDAY 5 December: the day in the digits' colour.
    char day[12], rest[20];
    snprintf(day, sizeof(day), "%s", CLOCK_DAYS[t.tm_wday]);
    for (char *p = day; *p; p++) *p = toupper(*p);
    snprintf(rest, sizeof(rest), "  %d %s", t.tm_mday, CLOCK_MONTHS[t.tm_mon]);
    gfx->setFont(FONT_NOTE_L);
    int dw = textWidth(gfx, day), rw = textWidth(gfx, rest);
    int dx = (SCREEN_WIDTH - dw - rw) / 2;
    drawTextCentredY(gfx, FONT_NOTE_L, day, dx, y + CLOCK_GAP, CLOCK_DATE_H, accent);
    drawTextCentredY(gfx, FONT_NOTE_L, rest, dx + dw, y + CLOCK_GAP, CLOCK_DATE_H, B_DIM);
    y += CLOCK_GAP + CLOCK_DATE_H;
  }

  // The minute going by: a thin bar filling up, in the gradient's colours.
  int barX = (SCREEN_WIDTH - CLOCK_BAR_W) / 2, barY = y + CLOCK_BAR_GAP;
  gfx->fillRect(barX, barY, CLOCK_BAR_W, CLOCK_BAR_H, B_LINE);
  int fill = CLOCK_BAR_W * (t.tm_sec + 1) / 60;
  for (int i = 0; i < fill; i++) {
    int f = i * 256 / CLOCK_BAR_W;
    gfx->drawFastVLine(barX + i, barY, CLOCK_BAR_H,
                       gfx->color565(ct[0] + (cb[0] - ct[0]) * f / 256, ct[1] + (cb[1] - ct[1]) * f / 256,
                                     ct[2] + (cb[2] - ct[2]) * f / 256));
  }
}

// =====================================================================
//                          THE WORDS FACE
// =====================================================================
const char *const HOUR_WORDS[] = {"twelve", "one", "two", "three", "four", "five", "six",
                                  "seven", "eight", "nine", "ten", "eleven"};
const char *const PAST_WORDS[] = {"", "five past", "ten past", "quarter past", "twenty past",
                                  "twenty-five past", "half past", "twenty-five to", "twenty to",
                                  "quarter to", "ten to", "five to"};
const int ARC_CX = SCREEN_WIDTH / 2, ARC_A = 132, ARC_B = 26, ARC_BASE = 150;

// The time in words, to the nearest five minutes: "almost" / "just gone"
// say which way. Line 1 is the lead-in ("almost half past"), line 2 the
// hour ("one", "two o'clock", "midnight").
void timeInWords(const struct tm &t, String &lead, String &hour) {
  int r = (t.tm_min + 2) / 5 * 5;  // nearest five
  int off = t.tm_min % 5;
  int h = t.tm_hour + (r > 30 ? 1 : 0);
  String how = off == 0 ? "" : off <= 2 ? "just gone" : "almost";
  int slot = (r / 5) % 12;
  if (r == 60) h = t.tm_hour + 1;
  h %= 24;
  if (slot == 0) {
    hour = h == 0 ? "midnight" : h == 12 ? "noon" : String(HOUR_WORDS[h % 12]) + " o'clock";
    lead = how.length() ? how : "it's";
  } else {
    hour = h == 0 ? "midnight" : h == 12 ? "noon" : HOUR_WORDS[h % 12];
    lead = (how.length() ? how + " " : String("")) + PAST_WORDS[slot];
  }
}

// A point along the arc, t from 0 (left) to 1 (right).
void arcPoint(float t, int &x, int &y) {
  x = ARC_CX - (int)(ARC_A * cosf(PI * t));
  y = ARC_BASE - (int)(ARC_B * sinf(PI * t));
}

void drawClockSun(int x, int y, uint16_t c) {
  gfx->fillCircle(x, y, 5, c);
  for (int i = 0; i < 8; i++) {
    float a = i * PI / 4;
    gfx->drawLine(x + (int)(8 * cosf(a)), y + (int)(8 * sinf(a)),
                  x + (int)(10 * cosf(a)), y + (int)(10 * sinf(a)), c);
  }
}

void drawClockMoon(int x, int y, uint16_t c) {
  gfx->fillCircle(x, y, 6, c);
  gfx->fillCircle(x + 3, y - 2, 5, B_BG);  // a crescent
}

void drawWordsClock(const struct tm &t) {
  String lead, hour;
  timeInWords(t, lead, hour);
  String key = "w|" + lead + "|" + hour + "|" + clockQuip + "|" + String(t.tm_hour * 60 + t.tm_min) +
               (clockDate ? "|" + String(t.tm_yday) : "");
  if (key == clockKey) return;
  clockKey = key;

  bool dark = darkTheme;
  uint16_t ink = dark ? gfx->color565(255, 240, 215) : gfx->color565(25, 30, 60);
  uint16_t soft = dark ? gfx->color565(225, 175, 110) : gfx->color565(80, 85, 95);
  uint16_t accent = dark ? gfx->color565(255, 140, 90) : gfx->color565(225, 85, 60);
  uint16_t sun = dark ? gfx->color565(255, 200, 60) : gfx->color565(245, 160, 0);
  uint16_t moon = dark ? gfx->color565(215, 225, 255) : gfx->color565(110, 120, 170);
  const int maxW = SCREEN_WIDTH - 20;

  gfx->fillRect(0, 0, SCREEN_WIDTH, BOTTOM_ROW_Y, B_BG);
  gfx->setTextSize(1);
  gfx->setTextWrap(false);

  // The line for the time of day.
  if (clockQuip.length()) {
    gfx->setFont(FONT_W_QUIP);
    String q = fitText(gfx, clockQuip, maxW);
    drawTextCentredY(gfx, FONT_W_QUIP, q, (SCREEN_WIDTH - textWidth(gfx, q)) / 2, 4, 18, accent);
  }
  // "almost half past", in italics.
  const uint8_t *pf = FONT_W_PHRASE;
  gfx->setFont(pf);
  if (textWidth(gfx, lead) > maxW) gfx->setFont(pf = FONT_W_PHR_SM);
  drawTextCentredY(gfx, pf, lead, (SCREEN_WIDTH - textWidth(gfx, lead)) / 2, 30, 22, soft);
  // The hour, big: the largest serif that fits.
  const uint8_t *hourFonts[] = {FONT_W_HOUR, FONT_W_HOUR2, FONT_W_HOUR3};
  const uint8_t *hf = hourFonts[2];
  for (const uint8_t *f : hourFonts) {
    gfx->setFont(f);
    if (textWidth(gfx, hour) <= maxW) { hf = f; break; }
  }
  gfx->setFont(hf);
  int16_t x1, y1;
  uint16_t bw, bh;
  gfx->getTextBounds(hour, 0, 0, &x1, &y1, &bw, &bh);
  int capH = capHeight(gfx);
  int base = 62 + (44 - capH) / 2 + capH;  // capitals centred in 62..106
  gfx->setTextColor(ink);
  gfx->setCursor((SCREEN_WIDTH - bw) / 2 - x1, base);
  gfx->print(hour);

  // The sun from sunrise to sunset, the moon from sunset to sunrise.
  int now = t.tm_hour * 60 + t.tm_min;
  float f = -1;
  bool day = false;
  if (sunriseMin >= 0 && sunsetMin > sunriseMin) {
    day = now >= sunriseMin && now < sunsetMin;
    if (day) f = (float)(now - sunriseMin) / (sunsetMin - sunriseMin);
    else {
      int night = 1440 - (sunsetMin - sunriseMin);
      int since = now >= sunsetMin ? now - sunsetMin : now + 1440 - sunsetMin;
      f = (float)since / night;
    }
  }
  for (int i = 0; i <= 48; i++) {
    float p = i / 48.0f;
    int x, y;
    arcPoint(p, x, y);
    gfx->fillCircle(x, y, 1, (f >= 0 && p <= f) ? (day ? sun : moon) : B_LINE);
  }
  if (f >= 0) {
    int x, y;
    arcPoint(f, x, y);
    gfx->fillCircle(x, y, 11, B_BG);  // a gap in the dots around it
    if (day) drawClockSun(x, y, sun);
    else drawClockMoon(x, y, moon);
  }
  if (clockDate) {
    char when[20];
    snprintf(when, sizeof(when), "%.3s %d %.3s", CLOCK_DAYS[t.tm_wday], t.tm_mday, CLOCK_MONTHS[t.tm_mon]);
    gfx->setFont(FONT_SMALL);
    drawTextCentredY(gfx, FONT_SMALL, when, (SCREEN_WIDTH - textWidth(gfx, when)) / 2, ARC_BASE - 10, 12, soft);
  }
}

// =====================================================================
//                         THE WEATHER FACE
// =====================================================================
const int WX_SPLIT = 196;       // the divider between the time and the weather
const int WX_CX = 258;          // centre of the weather side

// A gradient over the ink pixels of a box (from the digits face's colours).
void gradientInk(int x0, int y0, int x9, int y9, uint16_t ink) {
  uint8_t ct[3], cb[3];
  clockGradient(ct, cb);
  uint16_t *fb = gfx->getFramebuffer();
  x0 = max(0, x0); x9 = min(SCREEN_WIDTH, x9);
  y0 = max(0, y0); y9 = min(BOTTOM_ROW_Y, y9);
  for (int y = y0; y < y9; y++) {
    int f = (y - y0) * 256 / max(1, y9 - y0);
    uint16_t c = gfx->color565(ct[0] + (cb[0] - ct[0]) * f / 256, ct[1] + (cb[1] - ct[1]) * f / 256,
                               ct[2] + (cb[2] - ct[2]) * f / 256);
    uint16_t *row = fb + y * SCREEN_WIDTH;
    for (int i = x0; i < x9; i++)
      if (row[i] == ink) row[i] = c;
  }
}

// Today's icon; at night a moon for clear skies (with a cloud if partly).
void drawSkyIcon(int cx, int cy, int size) {
  if (wxNight && (wxIcon == "sun" || wxIcon == "partly")) {
    float k = size / 34.0;
    uint16_t moon = darkTheme ? gfx->color565(225, 230, 255) : gfx->color565(120, 130, 185);
    bool partly = wxIcon == "partly";
    int mx = cx + (partly ? 5 * k : 0), my = cy - (partly ? 6 * k : 0);
    int r = (partly ? 9 : 12) * k;
    gfx->fillCircle(mx, my, r, moon);
    gfx->fillCircle(mx + r * 0.55, my - r * 0.35, r * 0.85, B_BG);  // a crescent
    if (partly) drawCloud(cx - 2 * k, cy + 4 * k, k * 0.9, W_CLOUD);
    return;
  }
  drawWeatherIcon(wxIcon, cx, cy, size);
}

void drawWeatherClock(const struct tm &t) {
  String key = "x|" + String(t.tm_hour * 60 + t.tm_min) + "|" + wxKey + (clockDate ? "|" + String(t.tm_yday) : "");
  if (key == clockKey) return;
  clockKey = key;

  gfx->fillRect(0, 0, SCREEN_WIDTH, BOTTOM_ROW_Y, B_BG);
  gfx->setTextSize(1);
  gfx->setTextWrap(false);
  bool haveWx = wxKey.length() > 0;
  uint8_t ct[3], cb[3];
  clockGradient(ct, cb);
  uint16_t accent = gfx->color565(cb[0], cb[1], cb[2]);
  uint16_t ink = B_TEXT;
  const int left = 16;

  // The time, top left, in the digits face's gradient.
  char hh[3], mm[3];
  const char *ampm = "";
  if (clockHours == 12) {
    int h = t.tm_hour % 12;
    snprintf(hh, sizeof(hh), "%d", h == 0 ? 12 : h);
    ampm = t.tm_hour < 12 ? "am" : "pm";
  } else {
    snprintf(hh, sizeof(hh), "%02d", t.tm_hour);
  }
  snprintf(mm, sizeof(mm), "%02d", t.tm_min);
  String digits = String(hh) + ":" + mm;
  gfx->setFont(FONT_X_TIME);
  int16_t x1, y1;
  uint16_t bw, bh;
  gfx->getTextBounds(digits, 0, 0, &x1, &y1, &bw, &bh);
  int w = bw, lb = x1;
  gfx->getTextBounds("0", 0, 0, &x1, &y1, &bw, &bh);
  const int timeTop = 18;
  int base = timeTop + bh;
  gfx->setTextColor(ink);
  gfx->setCursor(left - lb, base);
  gfx->print(digits);
  gradientInk(left, timeTop - 2, left + w + 2, base + 2, ink);
  if (*ampm) {
    gfx->setFont(FONT_PILL);
    gfx->setTextColor(accent);
    gfx->setCursor(left + w + 5, base);
    gfx->print(ampm);
  }

  // The date under it: SATURDAY in the accent, 5 December below.
  if (clockDate) {
    char day[12], date[20];
    snprintf(day, sizeof(day), "%s", CLOCK_DAYS[t.tm_wday]);
    for (char *p = day; *p; p++) *p = toupper(*p);
    snprintf(date, sizeof(date), "%d %s", t.tm_mday, CLOCK_MONTHS[t.tm_mon]);
    drawTextCentredY(gfx, FONT_PILL, day, left, base + 12, 14, accent);
    drawTextCentredY(gfx, FONT_ROW, date, left, base + 30, 16, B_DIM);
  }

  gfx->drawFastVLine(WX_SPLIT, 18, 92, B_LINE);

  if (!haveWx) {
    drawTextCentredY(gfx, FONT_MED, "No weather", WX_CX - 36, 50, 20, B_DIM);
    return;
  }
  // Today's weather: the icon, the temperature now, the high and low.
  drawSkyIcon(WX_CX, 38, 46);
  String now = wxHasNow ? String(wxNow) + "°" : String(wxHigh) + "°";
  gfx->setFont(FONT_X_TEMP);
  uint16_t cream = darkTheme ? gfx->color565(255, 240, 215) : gfx->color565(25, 30, 60);
  drawTextCentredY(gfx, FONT_X_TEMP, now, WX_CX - textWidth(gfx, now) / 2 + 4, 66, 30, cream);
  String range = "H " + String(wxHigh) + "°   L " + String(wxLow) + "°";
  gfx->setFont(FONT_PART);
  drawTextCentredY(gfx, FONT_PART, range, WX_CX - textWidth(gfx, range) / 2, 100, 12, B_DIM);

  // A card along the bottom: the summary and the chance of rain.
  const int cardY = 120, cardH = 28;
  gfx->fillRoundRect(10, cardY, SCREEN_WIDTH - 20, cardH, 8, COL_CARD);
  String summary = wxSummary.length() ? wxSummary : String("Today");
  String rain = String(wxRain) + "% rain";
  gfx->setFont(FONT_PILL);
  int rw = textWidth(gfx, rain);
  // A small drop before the rain chance.
  int rx = SCREEN_WIDTH - 22 - rw;
  int dropX = rx - 9, dropY = cardY + cardH / 2;
  gfx->fillCircle(dropX, dropY + 2, 3, ICON_DROP);
  gfx->fillTriangle(dropX - 3, dropY + 1, dropX + 3, dropY + 1, dropX, dropY - 5, ICON_DROP);
  drawTextCentredY(gfx, FONT_PILL, rain, rx, cardY, cardH, COL_TEXT);
  String s = fitText(gfx, summary, dropX - 12 - 24);
  drawTextCentredY(gfx, FONT_PILL, s, 24, cardY, cardH, COL_TEXT);
}

// Backlight brightness, 0 (off) to 100. Active-low: the PWM duty is the
// time it's off. Without PWM, anything above 0 is fully on.
void setBacklight(int pct) {
  pct = constrain(pct, 0, 100);
  backlightPct = pct;
  if (backlightPwm) ledcWrite(TFT_BL, (100 - pct) * 256 / 100);
  else digitalWrite(TFT_BL, pct > 0 ? BL_ON : BL_OFF);
}
