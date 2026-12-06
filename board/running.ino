// running.ino: Running: the owner's Garmin runs as distance, moving time,
// average pace and number of runs this week, this month and this year, in
// three cards. The server does the sums and sends text. Same palette as Sky tonight (sky.ino).
// Part of the board sketch; shared state is declared in board.ino.

const int R_CARD_W = 100, R_GAP = 5;

uint16_t runningAccent() {
  return darkTheme ? gfx->color565(255, 120, 40) : gfx->color565(225, 80, 0);
}

// A running shoe, about 18 x 9 px, with its toe at the right.
void drawRunningShoe(int x, int y, uint16_t c) {
  gfx->fillRoundRect(x, y + 3, 18, 5, 2, c);        // the sole and upper
  gfx->fillRoundRect(x, y, 9, 6, 2, c);             // the heel and ankle
  gfx->fillTriangle(x + 8, y + 3, x + 14, y + 3, x + 8, y, c);
  gfx->drawFastHLine(x + 1, y + 8, 17, K_TEXT);     // the midsole
}

void drawRunningCard(int x, JsonObject p, const String &unit) {
  const int y = K_CARD_Y, cx = x + R_CARD_W / 2;
  gfx->fillRoundRect(x, y + 1, R_CARD_W, K_CARD_H, 9, K_SHADOW);
  gfx->fillRoundRect(x, y, R_CARD_W, K_CARD_H, 9, K_CARD);
  uint16_t accent = runningAccent();

  String label = p["label"] | "";
  label.toUpperCase();
  gfx->setFont(FONT_PILL_SM);
  drawTextCentredY(gfx, FONT_PILL_SM, label, cx - textWidth(gfx, label) / 2, y + 8, 14, K_TEXT);
  gfx->fillRoundRect(cx - 14, y + 25, 28, 3, 1, accent);

  // The distance, big, with "km" under it.
  String dist = p["distance"] | "0";
  const uint8_t *font = FONT_TEMP;
  gfx->setFont(font);
  if (textWidth(gfx, dist) > R_CARD_W - 10) { font = FONT_NOTE_L; gfx->setFont(font); }
  drawTextCentredY(gfx, font, dist, cx - textWidth(gfx, dist) / 2, y + 33, 30, accent);
  gfx->setFont(FONT_MED);
  drawTextCentredY(gfx, FONT_MED, unit, cx - textWidth(gfx, unit) / 2, y + 63, 16, K_DIM);

  gfx->drawFastHLine(x + 10, y + 86, R_CARD_W - 20, K_LINE);

  // Moving time, average pace and the number of runs. Older servers send
  // no pace or runs: just the time then.
  int ry = y + 92;
  drawRunningRow(x, ry, "Time", p["time"] | "0m");
  if (!p["pace"].isNull()) drawRunningRow(x, ry + 18, "Pace", p["pace"] | "-");
  if (!p["runs"].isNull()) drawRunningRow(x, ry + 36, "Runs", String((int)(p["runs"] | 0)));
}

// "Time        1h 05m": a dim label on the left, the value on the right.
void drawRunningRow(int x, int y, const String &label, const String &value) {
  const int x0 = x + 9, w = R_CARD_W - 18;
  gfx->setFont(FONT_SMALL);
  drawTextCentredY(gfx, FONT_SMALL, label, x0, y, 16, K_DIM);
  int lw = textWidth(gfx, label);
  gfx->setFont(FONT_PILL_SM);
  String v = fitText(gfx, value, w - lw - 4);
  drawTextCentredY(gfx, FONT_PILL_SM, v, x0 + w - textWidth(gfx, v), y, 16, K_TEXT);
}

void showRunning(JsonObject doc) {
  String key;
  for (const char *k : {"items", "unit", "note"}) serializeJson(doc[k], key);
  String title = doc["title"] | "Garmin Connect";
  if (title != weatherTitle) {
    weatherTitle = title;  // the bottom row: "Garmin Connect · Update in 9s"
    lastSecondShown = -1;
  }
  if (key == runningKey) return;
  runningKey = key;

  skyPalette(false);
  gfx->fillRect(0, 0, SCREEN_WIDTH, BOTTOM_ROW_Y, K_BG);
  JsonArray items = doc["items"].as<JsonArray>();
  if (items.size() == 0) {
    // No key yet, or Garmin isn't answering: one card with the note.
    const int x = 4, w = SCREEN_WIDTH - 8;
    gfx->fillRoundRect(x, K_CARD_Y + 1, w, K_CARD_H, 9, K_SHADOW);
    gfx->fillRoundRect(x, K_CARD_Y, w, K_CARD_H, 9, K_CARD);
    drawRunningShoe(SCREEN_WIDTH / 2 - 9, K_CARD_Y + 30, runningAccent());
    gfx->setFont(FONT_MED);
    std::vector<String> lines = wrapText(gfx, doc["note"] | "Nothing to show yet", w - 30);
    int ly = K_CARD_Y + 56;
    for (size_t i = 0; i < lines.size() && i < 4; i++, ly += 18) {
      drawTextCentredY(gfx, FONT_MED, lines[i], (SCREEN_WIDTH - textWidth(gfx, lines[i])) / 2, ly, 18, K_DIM);
    }
    return;
  }
  String unit = doc["unit"] | "km";
  for (int i = 0; i < 3 && i < (int)items.size(); i++) {
    drawRunningCard(R_GAP + i * (R_CARD_W + R_GAP), items[i], unit);
  }
}
