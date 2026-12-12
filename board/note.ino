// note.ino: A note sent from the board's page. It takes over the screen,
// as big as it fits, until BOOT is pressed (the server then clears it).
// Part of the board sketch; shared state is declared in board.ino.

// =====================================================================
//                               NOTE
// =====================================================================
const int NOTE_HEAD_H = 22;   // "Note from Sam · 20:31"
const int NOTE_PAD = 10;

void showNote(JsonObject msg) {
  String text = msg["text"] | "";
  String from = msg["from"] | "";
  String sent = msg["time"] | "";
  String key = text + "|" + from + "|" + sent;
  if (key == screenKey) return;  // already on screen
  screenKey = key;

  gfx->fillRect(0, 0, SCREEN_WIDTH, BOTTOM_ROW_Y, B_BG);
  gfx->fillRect(0, 0, 4, BOTTOM_ROW_Y, B_ROUTE);  // accent bar

  String head = from.length() ? "Note from " + from : String("Note");
  if (sent.length()) head += "  \xC2\xB7  " + sent;
  gfx->setFont(FONT_SMALL);
  head = fitText(gfx, head, SCREEN_WIDTH - 2 * NOTE_PAD);
  drawTextCentredY(gfx, FONT_SMALL, head, NOTE_PAD + 2, 2, NOTE_HEAD_H - 4, B_DIM);

  // The biggest font whose wrapped lines fit.
  const uint8_t *fonts[] = {FONT_NOTE_L, FONT_NOTE_M, FONT_NOTE_S, FONT_NOTE_XS};
  const int lineHs[] = {24, 19, 16, 14};
  const int areaW = SCREEN_WIDTH - 2 * NOTE_PAD - 4;
  const int areaH = BOTTOM_ROW_Y - NOTE_HEAD_H - 4;
  int f = 0;
  std::vector<String> lines;
  for (f = 0; f < 4; f++) {
    gfx->setFont(fonts[f]);
    gfx->setTextSize(1);
    lines = wrapText(gfx, text, areaW);
    if ((int)lines.size() * lineHs[f] <= areaH) break;
  }
  if (f == 4) f = 3;  // smallest; whatever doesn't fit is cut
  int n = min((int)lines.size(), areaH / lineHs[f]);
  int y = NOTE_HEAD_H + (areaH - n * lineHs[f]) / 2;
  for (int i = 0; i < n; i++) {
    gfx->setFont(fonts[f]);
    int w = textWidth(gfx, lines[i]);
    drawTextCentredY(gfx, fonts[f], lines[i], 4 + (SCREEN_WIDTH - 4 - w) / 2, y, lineHs[f], B_TEXT);
    y += lineHs[f];
  }
}
