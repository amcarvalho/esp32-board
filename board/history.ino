// history.ino: This day in history: the year in big type, how long ago,
// and what happened, in the biggest font that fits.
// Part of the board sketch; shared state is declared in board.ino.

// =====================================================================
//                              HISTORY
// =====================================================================
const int HIST_HEAD_H = 32;
const int HIST_PAD = 10;

void showHistory(JsonArray items, const String &title, const String &note) {
  String key = title + "|" + note;
  for (JsonObject e : items) key += "|" + String(e["year"] | "") + String(e["text"] | "");
  if (key == historyKey) return;  // already on screen
  historyKey = key;

  gfx->fillRect(0, 0, SCREEN_WIDTH, BOTTOM_ROW_Y, B_BG);
  if (items.size() == 0) {
    showMessage(note.length() ? note : String("Nothing for today"), B_TEXT);
    return;
  }
  JsonObject e = items[0];
  String year = e["year"] | "";
  String ago = e["ago"] | "";
  String text = e["text"] | "";

  // Head: 1914 · 112 years ago ............ 5 December
  drawTextCentredY(gfx, FONT_HUGE, year, HIST_PAD, 2, HIST_HEAD_H - 4, B_ROUTE);
  gfx->setFont(FONT_HUGE);
  int x = HIST_PAD + textWidth(gfx, year) + 8;
  gfx->setFont(FONT_SMALL);
  int dateW = textWidth(gfx, title);
  drawTextCentredY(gfx, FONT_SMALL, title, SCREEN_WIDTH - HIST_PAD - dateW, 2, HIST_HEAD_H - 4, B_DIM);
  String a = fitText(gfx, ago, SCREEN_WIDTH - HIST_PAD - dateW - 10 - x);
  drawTextCentredY(gfx, FONT_SMALL, a, x, 2, HIST_HEAD_H - 4, B_DIM);
  gfx->drawFastHLine(HIST_PAD, HIST_HEAD_H, SCREEN_WIDTH - 2 * HIST_PAD, B_LINE);

  // The event: the biggest font whose wrapped lines fit.
  const uint8_t *fonts[] = {FONT_NOTE_L, FONT_NOTE_M, FONT_NOTE_S, FONT_NOTE_XS};
  const int lineHs[] = {24, 19, 16, 14};
  const int areaW = SCREEN_WIDTH - 2 * HIST_PAD;
  const int areaTop = HIST_HEAD_H + 4, areaH = BOTTOM_ROW_Y - areaTop - 2;
  int f;
  std::vector<String> lines;
  for (f = 0; f < 4; f++) {
    gfx->setFont(fonts[f]);
    gfx->setTextSize(1);
    lines = wrapText(gfx, text, areaW);
    if ((int)lines.size() * lineHs[f] <= areaH) break;
  }
  if (f == 4) f = 3;  // smallest; whatever doesn't fit is cut
  int n = min((int)lines.size(), areaH / lineHs[f]);
  int y = areaTop + (areaH - n * lineHs[f]) / 2;
  for (int i = 0; i < n; i++) {
    drawTextCentredY(gfx, fonts[f], lines[i], HIST_PAD, y, lineHs[f], B_TEXT);
    y += lineHs[f];
  }
}
