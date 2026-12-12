// bins.ino: Bin day: when the next collection is, a wheelie bin in each
// bin's colour with its name, and the collection after it.
// Part of the board sketch; shared state is declared in board.ino.

// =====================================================================
//                               BINS
// =====================================================================
const int BIN_HEAD_H = 32;
const int BIN_ICON_Y = 44, BIN_ICON_W = 40, BIN_ICON_H = 54;
const int BIN_NAME_Y = 104, BIN_NAME_H = 18;
const int BIN_NEXT_Y = 130, BIN_NEXT_H = 18;

// "#1F6FD1" -> RGB565 (fallback if malformed).
uint16_t hexColour(const String &hex, uint16_t fallback) {
  if (hex.length() != 7 || hex[0] != '#') return fallback;
  long v = strtol(hex.c_str() + 1, nullptr, 16);
  return gfx->color565((v >> 16) & 0xFF, (v >> 8) & 0xFF, v & 0xFF);
}

uint16_t darker(uint16_t c) {
  uint8_t r = (c >> 11) & 31, g = (c >> 5) & 63, b = c & 31;
  return ((r * 6 / 10) << 11) | ((g * 6 / 10) << 5) | (b * 6 / 10);
}

void drawBin(int cx, int y, uint16_t colour) {
  const int w = BIN_ICON_W, h = BIN_ICON_H;
  uint16_t shade = darker(colour);
  int left = cx - w / 2;
  // Handle and lid.
  gfx->fillRoundRect(cx - 7, y - 3, 14, 5, 2, shade);
  gfx->fillRoundRect(left - 3, y, w + 6, 8, 2, colour);
  gfx->drawRoundRect(left - 3, y, w + 6, 8, 2, B_LINE);
  // Body, a little narrower at the bottom.
  int top = y + 9, bottom = y + h - 6;
  gfx->fillRect(left, top, w, bottom - top, colour);
  gfx->fillTriangle(left, top, left, bottom, left + 4, bottom, B_BG);
  gfx->fillTriangle(left + w - 1, top, left + w - 1, bottom, left + w - 5, bottom, B_BG);
  gfx->drawLine(left, top, left + 4, bottom, B_LINE);
  gfx->drawLine(left + w - 1, top, left + w - 5, bottom, B_LINE);
  gfx->drawFastHLine(left + 4, bottom, w - 8, B_LINE);
  // Ribs.
  for (int i = 1; i <= 3; i++) gfx->drawFastVLine(left + i * w / 4, top + 6, bottom - top - 12, shade);
  // Wheels.
  gfx->fillCircle(left + 7, y + h - 3, 4, darker(shade));
  gfx->fillCircle(left + w - 8, y + h - 3, 4, darker(shade));
}

void showBins(JsonArray items, const String &title, const String &date, const String &next, const String &note) {
  String key = title + "|" + date + "|" + next + "|" + note;
  for (JsonObject b : items) key += "|" + String(b["name"] | "") + String(b["colour"] | "");
  if (key == screenKey) return;  // already on screen
  screenKey = key;

  gfx->fillRect(0, 0, SCREEN_WIDTH, BOTTOM_ROW_Y, B_BG);
  int count = min(4, (int)items.size());
  if (count == 0) {
    showMessage(note.length() ? note : String("No collections coming up"), B_TEXT);
    return;
  }

  drawTextCentredY(gfx, FONT_HUGE, title, 8, 2, BIN_HEAD_H, B_TEXT);
  if (date.length() && date != title) {
    gfx->setFont(FONT_PILL);
    drawTextCentredY(gfx, FONT_PILL, date, SCREEN_WIDTH - 8 - textWidth(gfx, date), 2, BIN_HEAD_H, B_DIM);
  }

  int slot = SCREEN_WIDTH / count;
  for (int i = 0; i < count; i++) {
    JsonObject b = items[i];
    int cx = slot * i + slot / 2;
    drawBin(cx, BIN_ICON_Y, hexColour(b["colour"] | "", B_DIM));
    gfx->setFont(FONT_NOTE_S);
    String name = fitText(gfx, b["name"] | "", slot - 8);
    drawTextCentredY(gfx, FONT_NOTE_S, name, cx - textWidth(gfx, name) / 2, BIN_NAME_Y, BIN_NAME_H, B_TEXT);
  }

  if (next.length()) {
    gfx->drawFastHLine(8, BIN_NEXT_Y - 4, SCREEN_WIDTH - 16, B_LINE);
    gfx->setFont(FONT_SMALL);
    String n = fitText(gfx, next, SCREEN_WIDTH - 16);
    drawTextCentredY(gfx, FONT_SMALL, n, (SCREEN_WIDTH - textWidth(gfx, n)) / 2, BIN_NEXT_Y, BIN_NEXT_H, B_DIM);
  }
}
