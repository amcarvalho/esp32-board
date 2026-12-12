// air.ino: the Pollen display (mode "air"): today's grass, tree and weed
// pollen, each as a drawn icon inside a ring that fills a quarter per level
// (low, moderate, high, very high), under a one-line headline.
// Part of the board sketch; shared state is declared in board.ino.
// Uses the weather palette (W_*), light or dark.

// Pollen: Low, Moderate, High, Very high.
uint16_t pollenColour(int level) {
  if (level <= 1) return darkTheme ? gfx->color565(70, 200, 110) : gfx->color565(20, 160, 80);
  if (level == 2) return darkTheme ? gfx->color565(245, 180, 30) : gfx->color565(215, 140, 0);
  if (level == 3) return gfx->color565(240, 105, 30);
  return gfx->color565(220, 35, 35);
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

// ---------- icons, about 30 px, centred on (cx, cy) ----------

void drawGrassIcon(int cx, int cy, uint16_t c) {
  const int base = cy + 12;
  const int dx[] = {-11, -6, -2, 2, 6, 11}, h[] = {13, 20, 26, 23, 18, 12}, lean[] = {-7, -5, -2, 2, 5, 8};
  for (int i = 0; i < 6; i++) {
    int bx = cx + dx[i];
    gfx->fillTriangle(bx - 1, base, bx + 2, base, bx + lean[i], base - h[i], c);
  }
  gfx->fillRect(cx - 13, base, 27, 2, c);
}

void drawTreeIcon(int cx, int cy, uint16_t c) {
  gfx->fillRect(cx - 2, cy + 2, 5, 12, c);              // trunk
  gfx->fillRect(cx - 8, cy + 13, 17, 2, c);              // ground
  gfx->fillCircle(cx, cy - 7, 9, c);                     // canopy
  gfx->fillCircle(cx - 7, cy - 1, 7, c);
  gfx->fillCircle(cx + 7, cy - 1, 7, c);
}

void drawWeedIcon(int cx, int cy, uint16_t c) {
  gfx->fillRect(cx - 1, cy - 5, 2, 19, c);               // stem
  gfx->fillTriangle(cx, cy + 6, cx - 9, cy + 1, cx - 3, cy + 9, c);   // leaves
  gfx->fillTriangle(cx, cy + 3, cx + 9, cy - 2, cx + 3, cy + 6, c);
  gfx->fillRect(cx - 7, cy + 13, 15, 2, c);              // ground
  for (int a = 0; a < 360; a += 45) {                    // a seed head
    gfx->fillCircle(cx + cos(a * DEG_TO_RAD) * 6, cy - 10 + sin(a * DEG_TO_RAD) * 6, 2, c);
  }
  gfx->fillCircle(cx, cy - 10, 2, c);
}

void showAir(JsonObject doc) {
  String key;
  serializeJson(doc["pollen"], key);
  String title = doc["title"] | "";
  String headline = doc["headline"] | "";
  String note = doc["note"] | "";
  key += title + headline + note;
  if (title != weatherTitle) {
    weatherTitle = title;
    lastSecondShown = -1;  // bottom row shows the place name
  }
  if (key == screenKey) return;
  screenKey = key;

  gfx->fillRect(0, 0, SCREEN_WIDTH, BOTTOM_ROW_Y, W_BG);
  if (note.length()) {
    showMessage(note, W_DIM);
    return;
  }

  // "POLLEN TODAY", then the headline in the day's colour.
  int level = doc["level"] | 0;
  gfx->setFont(FONT_SMALL);
  drawTextCentredY(gfx, FONT_SMALL, "POLLEN TODAY", (SCREEN_WIDTH - textWidth(gfx, "POLLEN TODAY")) / 2, 5, 10, W_DIM);
  gfx->setFont(FONT_ROW);
  headline = fitText(gfx, headline, SCREEN_WIDTH - 20);
  drawTextCentredY(gfx, FONT_ROW, headline, (SCREEN_WIDTH - textWidth(gfx, headline)) / 2, 17, 18,
                   level ? pollenColour(level) : W_TEXT);

  JsonArray pollen = doc["pollen"].as<JsonArray>();
  if (pollen.isNull() || pollen.size() == 0) return;  // not forecast here: the headline says so

  // A ring per kind: a quarter lit per level, the icon inside.
  for (int i = 0; i < 3 && i < (int)pollen.size(); i++) {
    JsonObject p = pollen[i];
    int lvl = constrain((int)(p["level"] | 0), 0, 4);
    int cx = 55 + i * 105, cy = 80;
    uint16_t c = lvl ? pollenColour(lvl) : W_DIM;
    fillRingSegment(cx, cy, 27, 32, 0, 360, W_LINE);
    if (lvl) fillRingSegment(cx, cy, 27, 32, 270, 270 + lvl * 90, c);
    String name = p["name"] | "";
    if (name == "Grass") drawGrassIcon(cx, cy, c);
    else if (name == "Trees") drawTreeIcon(cx, cy, c);
    else drawWeedIcon(cx, cy, c);

    gfx->setFont(FONT_MED);
    drawTextCentredY(gfx, FONT_MED, name, cx - textWidth(gfx, name) / 2, 116, 13, W_TEXT);
    String word = p["word"] | "";
    gfx->setFont(FONT_PILL);
    drawTextCentredY(gfx, FONT_PILL, word, cx - textWidth(gfx, word) / 2, 131, 15, c);
  }
}
