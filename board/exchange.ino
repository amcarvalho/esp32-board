// exchange.ino: Exchange rate: one currency in another. On the left the
// rate in big type, its change since the working day before (green up, red
// down) and what 100 buys; on the right the last 30 days as a line, with
// the high and the low. The European Central Bank's reference rates.
// Part of the board sketch; shared state is declared in board.ino.

// =====================================================================
//                            EXCHANGE RATE
// =====================================================================
const int FX_PAD = 12;
const int FX_HEAD_H = 30;

void showExchange(JsonObject doc) {
  String key = jsonKey(doc, {"base", "quote", "rate", "change", "pct", "up", "date", "example", "chart", "low", "high", "note", "theme"});
  if (key == screenKey) return;
  screenKey = key;
  gfx->fillRect(0, 0, SCREEN_WIDTH, BOTTOM_ROW_Y, W_BG);
  gfx->setTextSize(1);

  // Head: GBP -> EUR ........................ ECB · 11 Dec
  String base = doc["base"] | "", quote = doc["quote"] | "", date = doc["date"] | "";
  int x = FX_PAD;
  drawTextCentredY(gfx, FONT_HUGE, base, x, 4, FX_HEAD_H - 8, W_TEXT);
  gfx->setFont(FONT_HUGE);
  x += textWidth(gfx, base) + 8;
  int ay = 4 + (FX_HEAD_H - 8) / 2;
  gfx->fillRect(x, ay - 1, 14, 3, W_DIM);
  gfx->fillTriangle(x + 14, ay - 6, x + 14, ay + 6, x + 21, ay, W_DIM);
  x += 29;
  drawTextCentredY(gfx, FONT_HUGE, quote, x, 4, FX_HEAD_H - 8, W_TEXT);
  if (date.length()) {
    String src = "ECB  \xC2\xB7  " + date;
    gfx->setFont(FONT_SMALL);
    drawTextCentredY(gfx, FONT_SMALL, src, SCREEN_WIDTH - FX_PAD - textWidth(gfx, src), 4, FX_HEAD_H - 8, W_DIM);
  }
  gfx->drawFastHLine(FX_PAD, FX_HEAD_H, SCREEN_WIDTH - 2 * FX_PAD, W_LINE);

  String rate = doc["rate"] | "";
  if (!rate.length()) {
    String note = doc["note"] | "No rates just now";
    gfx->setFont(FONT_PILL);
    note = fitText(gfx, note, SCREEN_WIDTH - 2 * FX_PAD);
    drawTextCentredY(gfx, FONT_PILL, note, (SCREEN_WIDTH - textWidth(gfx, note)) / 2, 80, 16, W_TEXT);
    return;
  }

  // Left: the rate, the change, what 100 buys.
  drawTextCentredY(gfx, FONT_X_TEMP, rate, FX_PAD, 42, 30, W_TEXT);
  String change = doc["change"] | "", pct = doc["pct"] | "";
  bool hasUp = !doc["up"].isNull(), up = doc["up"] | false;
  uint16_t moveColour = !hasUp ? W_DIM : up ? COL_GOOD : COL_SEVERE;
  int cy = 92;
  if (change.length()) {
    int tx = FX_PAD;
    if (hasUp) {  // a triangle up or down
      if (up) gfx->fillTriangle(tx, cy + 5, tx + 10, cy + 5, tx + 5, cy - 4, moveColour);
      else gfx->fillTriangle(tx, cy - 4, tx + 10, cy - 4, tx + 5, cy + 5, moveColour);
      tx += 15;
    }
    drawTextCentredY(gfx, FONT_PILL, change + "  (" + pct + ")", tx, cy - 7, 14, moveColour);
    drawTextCentredY(gfx, FONT_SMALL, "since the working day before", FX_PAD, cy + 11, 10, W_DIM);
  }
  drawTextCentredY(gfx, FONT_SMALL, doc["example"] | "", FX_PAD, 128, 10, W_DIM);

  // Right: the last 30 days.
  JsonArray chart = doc["chart"].as<JsonArray>();
  const int x0 = 178, x1 = SCREEN_WIDTH - FX_PAD, y0 = 50, y1 = 124;
  String high = doc["high"] | "", low = doc["low"] | "";
  gfx->setFont(FONT_SMALL);
  drawTextCentredY(gfx, FONT_SMALL, "High " + high, x1 - textWidth(gfx, "High " + high), 36, 10, W_DIM);
  drawTextCentredY(gfx, FONT_SMALL, "Low " + low, x1 - textWidth(gfx, "Low " + low), 130, 10, W_DIM);
  drawTextCentredY(gfx, FONT_SMALL, "30 days", x0, 130, 10, W_DIM);
  int n = chart.size();
  if (n < 2) return;
  int first = chart[0] | 0, last = chart[n - 1] | 0;
  uint16_t lineColour = last >= first ? COL_GOOD : COL_SEVERE;
  int px = 0, py = 0;
  for (int i = 0; i < n; i++) {
    int v = constrain((int)(chart[i] | 0), 0, 100);
    int cx = x0 + (long)(x1 - x0) * i / (n - 1);
    int cyy = y1 - (long)(y1 - y0) * v / 100;
    if (i) {
      // Shade under the line, then the line two pixels thick.
      for (int sx = px; sx <= cx; sx++) {
        int sy = py + (long)(cyy - py) * (sx - px) / max(1, cx - px);
        gfx->drawFastVLine(sx, sy + 2, y1 - sy - 1, W_CARD);
      }
      gfx->drawLine(px, py, cx, cyy, lineColour);
      gfx->drawLine(px, py + 1, cx, cyy + 1, lineColour);
    }
    px = cx;
    py = cyy;
  }
  gfx->drawFastHLine(x0, y1 + 1, x1 - x0 + 1, W_LINE);
  gfx->fillCircle(px, py, 3, lineColour);
}
