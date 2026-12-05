// clock.ino: the clock display: the time in big digits and the date, from
// the board's own clock (NTP), redrawn when the minute changes. The server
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

void showClock(int hours, bool date) {
  int h = hours == 12 ? 12 : 24;
  if (h != clockHours || date != clockDate) clockKey = "";  // settings changed: redraw
  clockHours = h;
  clockDate = date;
  drawClock();
}

// Draws the time if the minute (or the date) changed since last time.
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
  char digits[6];
  const char *ampm = "";
  if (clockHours == 12) {
    int h = t.tm_hour % 12;
    snprintf(digits, sizeof(digits), "%d:%02d", h == 0 ? 12 : h, t.tm_min);
    ampm = t.tm_hour < 12 ? "am" : "pm";
  } else {
    snprintf(digits, sizeof(digits), "%02d:%02d", t.tm_hour, t.tm_min);
  }
  String key = String(digits) + ampm + (clockDate ? "|" + String(t.tm_yday) : "");
  if (key == clockKey) return;
  clockKey = key;

  gfx->fillRect(0, 0, SCREEN_WIDTH, BOTTOM_ROW_Y, B_BG);
  gfx->setTextSize(1);
  // am/pm beside the digits, in small type.
  gfx->setFont(FONT_HUGE);
  int ampmW = *ampm ? textWidth(gfx, ampm) + 6 : 0;
  // The biggest digits that fit across.
  const uint8_t *font = FONT_CLOCK;
  gfx->setFont(font);
  if (textWidth(gfx, digits) + ampmW > SCREEN_WIDTH - 16) {
    font = FONT_CLOCK_SM;
    gfx->setFont(font);
  }
  // Measure the ink, not the advance: x1 is the first glyph's left bearing.
  int16_t x1, y1;
  uint16_t bw, bh;
  gfx->setTextWrap(false);
  gfx->getTextBounds(digits, 0, 0, &x1, &y1, &bw, &bh);
  int w = bw, left = x1;
  // Digits-only font: measure a digit for the height (no capital H).
  gfx->getTextBounds("0", 0, 0, &x1, &y1, &bw, &bh);
  int total = bh + (clockDate ? CLOCK_GAP + CLOCK_DATE_H : 0);
  int top = (BOTTOM_ROW_Y - total) / 2;
  int x = (SCREEN_WIDTH - w - ampmW) / 2;
  gfx->setTextColor(B_TEXT);  // warm amber on the dark screen
  gfx->setCursor(x - left, top + bh);
  gfx->print(digits);
  if (*ampm) {
    gfx->setFont(FONT_HUGE);
    gfx->setTextColor(B_DIM);
    gfx->setCursor(x + w + 6, top + bh);
    gfx->print(ampm);
  }
  if (clockDate) {
    char when[32];
    snprintf(when, sizeof(when), "%s %d %s", CLOCK_DAYS[t.tm_wday], t.tm_mday, CLOCK_MONTHS[t.tm_mon]);
    gfx->setFont(FONT_NOTE_L);
    drawTextCentredY(gfx, FONT_NOTE_L, when, (SCREEN_WIDTH - textWidth(gfx, when)) / 2,
                     top + bh + CLOCK_GAP, CLOCK_DATE_H, B_DIM);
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
