// clock.ino: the clock display: the time in big digits and the date, from
// the board's own clock (NTP), redrawn every second (the colon blinks, a bar fills
// up over the minute). The server
// only says 24/12-hour, whether to show the date, and the brightness.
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

void showClock(int hours, bool date) {
  int h = hours == 12 ? 12 : 24;
  if (h != clockHours || date != clockDate) clockKey = "";  // settings changed: redraw
  clockHours = h;
  clockDate = date;
  drawClock();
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

// Backlight brightness, 0 (off) to 100. Active-low: the PWM duty is the
// time it's off. Without PWM, anything above 0 is fully on.
void setBacklight(int pct) {
  pct = constrain(pct, 0, 100);
  backlightPct = pct;
  if (backlightPwm) ledcWrite(TFT_BL, (100 - pct) * 256 / 100);
  else digitalWrite(TFT_BL, pct > 0 ? BL_ON : BL_OFF);
}
