// headlines.ino: Headlines: a BBC News headline in the biggest font that
// fits, its summary under it, and how long ago it was published.
// Part of the board sketch; shared state is declared in board.ino.

const int NEWS_HEAD_H = 24;
const int NEWS_PAD = 10;

void showHeadlines(JsonArray items, const String &title, const String &position, const String &note) {
  String key = title + "|" + position + "|" + note;
  for (JsonObject e : items) key += "|" + String(e["title"] | "") + String(e["text"] | "") + String(e["ago"] | "");
  if (key == screenKey) return;  // already on screen
  screenKey = key;

  gfx->fillRect(0, 0, SCREEN_WIDTH, BOTTOM_ROW_Y, B_BG);
  if (items.size() == 0) {
    showMessage(note.length() ? note : String("No headlines just now"), B_TEXT);
    return;
  }
  JsonObject e = items[0];
  String headline = e["title"] | "";
  String text = e["text"] | "";
  String ago = e["ago"] | "";

  // Head: BBC NEWS ................................ 35 min ago  ·  3 of 10
  uint16_t red = darkTheme ? gfx->color565(255, 80, 80) : gfx->color565(190, 20, 30);
  String head = title;
  head.toUpperCase();
  drawTextCentredY(gfx, FONT_PILL_SM, head, NEWS_PAD, 4, NEWS_HEAD_H - 8, red);
  String right = ago.length() && position.length() ? ago + "  \xC2\xB7  " + position : ago + position;
  gfx->setFont(FONT_SMALL);
  gfx->setTextSize(1);
  drawTextCentredY(gfx, FONT_SMALL, right, SCREEN_WIDTH - NEWS_PAD - textWidth(gfx, right), 4, NEWS_HEAD_H - 8, B_DIM);
  gfx->drawFastHLine(NEWS_PAD, NEWS_HEAD_H, SCREEN_WIDTH - 2 * NEWS_PAD, B_LINE);

  // The headline: the biggest font that leaves room for two lines of the
  // summary (or, without one, that fits); then as much summary as fits.
  const uint8_t *fonts[] = {FONT_NOTE_L, FONT_NOTE_M, FONT_NOTE_S, FONT_NOTE_XS};
  const int lineHs[] = {24, 19, 16, 14};
  const int areaW = SCREEN_WIDTH - 2 * NEWS_PAD, top = NEWS_HEAD_H + 6, bottom = BOTTOM_ROW_Y - 2;
  const int textH = 15, want = text.length() ? 2 * textH + 6 : 0;
  int f;
  std::vector<String> lines;
  for (f = 0; f < 4; f++) {
    gfx->setFont(fonts[f]);
    gfx->setTextSize(1);
    lines = wrapText(gfx, headline, areaW);
    if ((int)lines.size() * lineHs[f] <= bottom - top - want) break;
  }
  if (f == 4) f = 3;
  int n = min((int)lines.size(), (bottom - top) / lineHs[f]);
  int y = top;
  for (int i = 0; i < n; i++) {
    drawTextCentredY(gfx, fonts[f], lines[i], NEWS_PAD, y, lineHs[f], B_TEXT);
    y += lineHs[f];
  }
  if (!text.length()) return;
  y += 6;
  gfx->setFont(FONT_MED);
  gfx->setTextSize(1);
  std::vector<String> more = wrapText(gfx, text, areaW);
  int room = (bottom - y) / textH;
  for (int i = 0; i < (int)more.size() && i < room; i++) {
    String line = more[i];
    if (i == room - 1 && i < (int)more.size() - 1) line = fitText(gfx, line + "...", areaW);
    drawTextCentredY(gfx, FONT_MED, line, NEWS_PAD, y, textH, B_DIM);
    y += textH;
  }
}
