// air.ino: Air quality display: the UK air quality index (DAQI, 1-10) on a
// ten-step gauge, its next 24 hours as bars, and today's pollen.
// Part of the board sketch; shared state is declared in board.ino.
// Uses the weather palette (W_*), light or dark.

const int A_CARD_Y = 3, A_CARD_H = 148, A_CARD_W = 154, A_PAD = 7;

// DEFRA's colours for indices 1-10.
uint16_t daqiColour(int index) {
  static const uint8_t rgb[10][3] = {
    {156, 255, 156}, {49, 255, 0}, {49, 207, 0}, {255, 255, 0}, {255, 207, 0},
    {255, 154, 0}, {255, 100, 100}, {255, 0, 0}, {153, 0, 0}, {206, 48, 255}};
  index = constrain(index, 1, 10);
  return gfx->color565(rgb[index - 1][0], rgb[index - 1][1], rgb[index - 1][2]);
}

// Pollen: Low, Moderate, High, Very high.
uint16_t pollenColour(int level) {
  if (level <= 1) return gfx->color565(60, 175, 80);
  if (level == 2) return gfx->color565(240, 170, 0);
  if (level == 3) return gfx->color565(240, 100, 30);
  return gfx->color565(215, 30, 30);
}

// A ring segment between two angles (degrees, 0 = right, 270 = up).
void fillRingSegment(int cx, int cy, int r0, int r1, float a0, float a1, uint16_t colour) {
  const float step = 3;
  for (float a = a0; a < a1; a += step) {
    float b = min(a + step, a1);
    float ca = cos(a * DEG_TO_RAD), sa = sin(a * DEG_TO_RAD);
    float cb = cos(b * DEG_TO_RAD), sb = sin(b * DEG_TO_RAD);
    int x1 = cx + r0 * ca, y1 = cy + r0 * sa, x2 = cx + r1 * ca, y2 = cy + r1 * sa;
    int x3 = cx + r0 * cb, y3 = cy + r0 * sb, x4 = cx + r1 * cb, y4 = cy + r1 * sb;
    gfx->fillTriangle(x1, y1, x2, y2, x4, y4, colour);
    gfx->fillTriangle(x1, y1, x4, y4, x3, y3, colour);
  }
}

void airCard(int x) {
  gfx->fillRoundRect(x, A_CARD_Y + 1, A_CARD_W, A_CARD_H, 9, W_SHADOW);
  gfx->fillRoundRect(x, A_CARD_Y, A_CARD_W, A_CARD_H, 9, W_CARD);
}

void showAir(JsonObject doc) {
  String key;
  serializeJson(doc["aqi"], key);
  serializeJson(doc["hours"], key);
  serializeJson(doc["pollen"], key);
  serializeJson(doc["peak"], key);
  String title = doc["title"] | "";
  String note = doc["note"] | "";
  key += title + note + String((int)(doc["start"] | 0));
  if (title != weatherTitle) {
    weatherTitle = title;
    lastSecondShown = -1;  // bottom row shows the place name
  }
  if (key == airKey) return;
  airKey = key;

  gfx->fillRect(0, 0, SCREEN_WIDTH, BOTTOM_ROW_Y, W_BG);
  JsonObject aqi = doc["aqi"];
  if (aqi.isNull()) {
    showMessage(note.length() ? note : "No air quality forecast", W_DIM);
    return;
  }
  drawAirGauge(aqi, 4);
  drawAirForecast(doc, 4 + A_CARD_W + 4);
}

void drawAirGauge(JsonObject aqi, int x) {
  const int y = A_CARD_Y, innerW = A_CARD_W - 2 * A_PAD;
  int index = aqi["index"] | 1;
  airCard(x);
  drawTextCentredY(gfx, FONT_PILL, "AIR QUALITY", x + A_PAD + 2, y + 4, 16, W_TEXT);
  gfx->setFont(FONT_SMALL);
  drawTextCentredY(gfx, FONT_SMALL, "Now", x + A_CARD_W - A_PAD - 2 - textWidth(gfx, "Now"), y + 4, 16, W_DIM);

  // Ten steps over the top half of a ring, lit up to the index.
  const int cx = x + A_CARD_W / 2, cy = y + 88, r0 = 37, r1 = 50;
  for (int i = 0; i < 10; i++) {
    float a0 = 180 + i * 18 + 1, a1 = a0 + 16;
    fillRingSegment(cx, cy, r0, r1, a0, a1, i < index ? daqiColour(i + 1) : W_LINE);
  }
  String num = String(index);
  gfx->setFont(FONT_TEMP);
  drawTextCentredY(gfx, FONT_TEMP, num, cx - textWidth(gfx, num) / 2, cy - 34, 30, W_TEXT);
  gfx->setFont(FONT_SMALL);
  drawTextCentredY(gfx, FONT_SMALL, "1", cx - (r0 + r1) / 2 - 2, cy + 3, 10, W_DIM);
  drawTextCentredY(gfx, FONT_SMALL, "10", cx + (r0 + r1) / 2 - 5, cy + 3, 10, W_DIM);

  // The band in a pill of its colour.
  String band = aqi["band"] | "";
  gfx->setFont(FONT_PILL);
  int pillW = textWidth(gfx, band) + 22, pillH = 18, pillY = cy + 4;
  gfx->fillRoundRect(cx - pillW / 2, pillY, pillW, pillH, pillH / 2, daqiColour(index));
  drawTextCentredY(gfx, FONT_PILL, band, cx - textWidth(gfx, band) / 2, pillY, pillH, index >= 9 ? WHITE : INK);

  // What's behind it, and the advice.
  String main = "Mostly " + String((const char *)(aqi["main"] | ""));
  gfx->setFont(FONT_SMALL);
  drawTextCentredY(gfx, FONT_SMALL, main, cx - textWidth(gfx, main) / 2, y + 116, 11, W_DIM);
  String advice = fitText(gfx, aqi["advice"] | "", innerW);
  drawTextCentredY(gfx, FONT_SMALL, advice, cx - textWidth(gfx, advice) / 2, y + 130, 11, W_TEXT);
}

void drawAirForecast(JsonObject doc, int x) {
  const int y = A_CARD_Y, innerW = A_CARD_W - 2 * A_PAD, x0 = x + A_PAD;
  airCard(x);
  drawTextCentredY(gfx, FONT_PILL, "NEXT 24H", x0 + 2, y + 4, 16, W_TEXT);
  JsonObject peak = doc["peak"];
  if (!peak.isNull()) {
    String p = "Peak " + String((int)(peak["index"] | 0)) + " \xC2\xB7 " + String((const char *)(peak["at"] | ""));
    gfx->setFont(FONT_SMALL);
    drawTextCentredY(gfx, FONT_SMALL, p, x + A_CARD_W - A_PAD - 2 - textWidth(gfx, p), y + 4, 16, W_DIM);
  }

  // A bar an hour, as tall as its index, in its colour; faint lines at
  // the tops of Low (3) and Moderate (6).
  JsonArray hours = doc["hours"].as<JsonArray>();
  const int base = y + 68, unit = 4;
  for (int level : {3, 6}) {
    for (int dx = 0; dx < innerW; dx += 4) gfx->drawPixel(x0 + dx, base - level * unit, W_LINE);
  }
  int n = hours.size();
  for (int i = 0; i < n && i < 24; i++) {
    int index = hours[i] | 0;
    int bx = x0 + i * innerW / 24;
    int h = max(2, index * unit);
    gfx->fillRect(bx, base - h, 4, h, index ? daqiColour(index) : W_LINE);
  }
  gfx->drawFastHLine(x0, base + 1, innerW, W_LINE);
  int start = doc["start"] | 0;
  gfx->setFont(FONT_SMALL);
  for (int i = 0; i < 24; i += 6) {
    char label[6];
    if (i == 0) strcpy(label, "Now");
    else snprintf(label, sizeof(label), "%02d", (start + i) % 24);
    drawTextCentredY(gfx, FONT_SMALL, label, x0 + i * innerW / 24, base + 4, 10, W_DIM);
  }

  gfx->drawFastHLine(x0, y + 86, innerW, W_LINE);

  // Pollen: a row each for grass, trees and weeds, with a four-step meter.
  drawTextCentredY(gfx, FONT_SMALL, "POLLEN TODAY", x0 + 2, y + 89, 12, W_DIM);
  JsonArray pollen = doc["pollen"].as<JsonArray>();
  if (pollen.isNull() || pollen.size() == 0) {
    drawTextCentredY(gfx, FONT_MED, "Not forecast here", x0 + 2, y + 112, 14, W_DIM);
    return;
  }
  for (int i = 0; i < 3 && i < (int)pollen.size(); i++) {
    JsonObject p = pollen[i];
    int ry = y + 103 + i * 14, level = p["level"] | 0;
    drawTextCentredY(gfx, FONT_MED, p["name"] | "", x0 + 2, ry, 13, W_TEXT);
    for (int s = 0; s < 4; s++) {
      gfx->fillRoundRect(x0 + 44 + s * 11, ry + 4, 9, 6, 2, s < level ? pollenColour(level) : W_LINE);
    }
    String word = p["word"] | "";
    gfx->setFont(FONT_SMALL);
    drawTextCentredY(gfx, FONT_SMALL, word, x0 + innerW - 2 - textWidth(gfx, word), ry, 13,
                     level >= 3 ? pollenColour(level) : W_DIM);
  }
}
