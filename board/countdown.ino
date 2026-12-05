// countdown.ino: Countdown: days until the next event in big numbers, with
// its name and date, and the next two events below.
// Part of the board sketch; shared state is declared in board.ino.

// =====================================================================
//                              COUNTDOWN
// =====================================================================
const int CD_NAME_Y = 4, CD_NAME_H = 24;
const int CD_NUM_Y = 29, CD_NUM_H = 46;
const int CD_DATE_Y = 81, CD_DATE_H = 16;
const int CD_LIST_Y = 104, CD_ROW_H = 24;

void showCountdown(JsonArray items, const String &note) {
  String key = note;
  for (JsonObject e : items) key += "|" + String(e["name"] | "") + String(e["when"] | "") + String(e["date"] | "");
  if (key == countdownKey) return;  // already on screen
  countdownKey = key;

  gfx->fillRect(0, 0, SCREEN_WIDTH, BOTTOM_ROW_Y, B_BG);
  if (items.size() == 0) {
    showMessage(note.length() ? note : String("No events coming up"), B_TEXT);
    return;
  }

  JsonObject next = items[0];
  int days = next["days"] | 0;
  int shown = min(3, (int)items.size());
  // With nothing listed below, the next event sits lower, in the middle.
  int dy = shown == 1 ? 26 : 0;

  centredText(FONT_NOTE_M, next["name"] | "", SCREEN_WIDTH / 2, CD_NAME_Y + dy, CD_NAME_H, B_TEXT, SCREEN_WIDTH - 16);
  if (days <= 1) {
    String big = days == 0 ? "Today!" : "Tomorrow";
    centredText(FONT_NOTE_L, big, SCREEN_WIDTH / 2, CD_NUM_Y + dy, CD_NUM_H, B_DUE, SCREEN_WIDTH - 16);
  } else {
    // "23" in big digits, then "days".
    String num = String(days);
    gfx->setFont(FONT_COUNT);
    int nw = textWidth(gfx, num);
    gfx->setFont(FONT_BIG);
    int lw = textWidth(gfx, " days");
    int x = (SCREEN_WIDTH - nw - lw) / 2;
    // The digits-only font has no "H" for capHeight(): measure a digit.
    int16_t bx, by;
    uint16_t bw, bh;
    gfx->setFont(FONT_COUNT);
    gfx->setTextSize(1);
    gfx->getTextBounds("0", 0, 0, &bx, &by, &bw, &bh);
    int base = CD_NUM_Y + dy + (CD_NUM_H + bh) / 2;
    gfx->setTextColor(B_DUE);
    gfx->setCursor(x, base);
    gfx->print(num);
    // "days" sits on the number's baseline.
    gfx->setFont(FONT_BIG);
    gfx->setTextColor(B_TEXT);
    gfx->setCursor(x + nw, base);
    gfx->print(" days");
  }
  centredText(FONT_SMALL, next["date"] | "", SCREEN_WIDTH / 2, CD_DATE_Y + dy, CD_DATE_H, B_DIM, SCREEN_WIDTH - 16);

  if (shown > 1) gfx->drawFastHLine(8, CD_LIST_Y - 4, SCREEN_WIDTH - 16, B_LINE);
  for (int i = 1; i < shown; i++) {
    JsonObject e = items[i];
    int y = CD_LIST_Y + (i - 1) * CD_ROW_H;
    String when = e["when"] | "";
    gfx->setFont(FONT_ROW);
    int ww = textWidth(gfx, when);
    drawTextCentredY(gfx, FONT_ROW, when, SCREEN_WIDTH - 10 - ww, y, CD_ROW_H, B_DUE);
    String name = fitText(gfx, e["name"] | "", SCREEN_WIDTH - 30 - ww);
    drawTextCentredY(gfx, FONT_ROW, name, 10, y, CD_ROW_H, B_TEXT);
  }
}
