// riddle.ino: riddle of the day: the riddle in the biggest type that fits,
// the answer in a card once BOOT was held, and what holding BOOT does.
// Part of the sketch; shared state is declared in board.ino.

// =====================================================================
//                               RIDDLE
// =====================================================================
const int RID_HEAD_H = 24;
const int RID_PAD = 12;

// A speech bubble with a question mark, 20 x 18 px from (x, y).
void drawRiddleIcon(int x, int y) {
  uint16_t bubble = darkTheme ? gfx->color565(150, 80, 240) : gfx->color565(130, 60, 220);
  uint16_t mark = gfx->color565(255, 215, 50);
  gfx->fillCircle(x - 7, y + 14, 1, gfx->color565(255, 120, 170));   // thought dots: pink,
  gfx->fillCircle(x - 3, y + 10, 2, gfx->color565(255, 150, 50));    // orange
  gfx->fillRoundRect(x, y, 20, 14, 4, bubble);
  gfx->fillTriangle(x + 4, y + 13, x + 10, y + 13, x + 4, y + 18, bubble);  // the tail
  gfx->drawFastHLine(x + 4, y + 1, 12, darkTheme ? gfx->color565(190, 140, 255) : gfx->color565(170, 120, 245));  // a shine
  gfx->setFont(FONT_PILL_SM);
  drawTextCentredY(gfx, FONT_PILL_SM, "?", x + (20 - textWidth(gfx, "?")) / 2, y, 14, mark);
}

void showRiddle(JsonArray items, const String &title, const String &hint) {
  JsonObject r = items[0];
  String text = r["text"] | "";
  String answer = r["answer"] | "";
  String key = title + "|" + text + "|" + answer + "|" + hint;
  if (key == screenKey) return;  // already on screen
  screenKey = key;
  riddleRevealed = answer.length() > 0;

  uint16_t accent = darkTheme ? gfx->color565(255, 170, 90) : gfx->color565(150, 70, 200);
  gfx->fillRect(0, 0, SCREEN_WIDTH, BOTTOM_ROW_Y, B_BG);
  String head = title;
  head.toUpperCase();
  drawTextCentredY(gfx, FONT_PILL_SM, head, RID_PAD, 4, RID_HEAD_H - 8, accent);
  drawRiddleIcon(SCREEN_WIDTH - RID_PAD - 20, 2);
  gfx->drawFastHLine(RID_PAD, RID_HEAD_H, SCREEN_WIDTH - 2 * RID_PAD, B_LINE);

  // The answer card and the hint at the bottom; the riddle fills the rest.
  const int hintH = 14, cardH = 30;
  int bottom = BOTTOM_ROW_Y - hintH - 2;
  if (riddleRevealed) bottom -= cardH + 6;

  const uint8_t *fonts[] = {FONT_NOTE_L, FONT_NOTE_M, FONT_NOTE_S, FONT_NOTE_XS};
  const int lineHs[] = {24, 19, 16, 14};
  const int areaW = SCREEN_WIDTH - 2 * RID_PAD, areaTop = RID_HEAD_H + 4, areaH = bottom - areaTop;
  int f;
  std::vector<String> lines;
  for (f = 0; f < 4; f++) {
    gfx->setFont(fonts[f]);
    gfx->setTextSize(1);
    lines = wrapText(gfx, text, areaW);
    if ((int)lines.size() * lineHs[f] <= areaH) break;
  }
  if (f == 4) f = 3;
  int n = min((int)lines.size(), areaH / lineHs[f]);
  int y = areaTop + (areaH - n * lineHs[f]) / 2;
  for (int i = 0; i < n; i++) {
    gfx->setFont(fonts[f]);
    drawTextCentredY(gfx, fonts[f], lines[i], (SCREEN_WIDTH - textWidth(gfx, lines[i])) / 2, y, lineHs[f], B_TEXT);
    y += lineHs[f];
  }

  if (riddleRevealed) {
    int cy = bottom + 4;
    gfx->fillRoundRect(RID_PAD, cy, SCREEN_WIDTH - 2 * RID_PAD, cardH, 8, COL_CARD);
    gfx->setFont(FONT_NOTE_M);
    String a = fitText(gfx, answer, SCREEN_WIDTH - 2 * RID_PAD - 16);
    drawTextCentredY(gfx, FONT_NOTE_M, a, (SCREEN_WIDTH - textWidth(gfx, a)) / 2, cy, cardH, accent);
  }
  gfx->setFont(FONT_SMALL);
  drawTextCentredY(gfx, FONT_SMALL, hint, (SCREEN_WIDTH - textWidth(gfx, hint)) / 2, BOTTOM_ROW_Y - hintH, hintH - 2, B_DIM);
}
