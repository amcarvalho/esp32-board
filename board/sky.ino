// sky.ino: Sky tonight, for astrophotography: when it's dark, whether the
// sky will be clear (cloud by the hour), the Moon, and the best targets in
// the directions the owner can see. Night vision draws it all in red.
// Part of the board sketch; shared state is declared in board.ino.


// The palette for this screen: the theme's, or red on black.
void skyPalette(bool red) {
  if (red) {
    K_BG = BLACK;
    K_CARD = gfx->color565(26, 0, 0);
    K_SHADOW = BLACK;
    K_TEXT = gfx->color565(255, 70, 50);
    K_DIM = gfx->color565(175, 40, 28);
    K_LINE = gfx->color565(70, 10, 8);
    K_GOOD = gfx->color565(255, 90, 60);
    K_WARN = gfx->color565(210, 55, 35);
    K_BAD = gfx->color565(140, 28, 18);
    K_CLOUD = gfx->color565(110, 22, 14);
    K_MOON = gfx->color565(255, 90, 60);
  } else {
    K_BG = W_BG;
    K_CARD = W_CARD;
    K_SHADOW = W_SHADOW;
    K_TEXT = W_TEXT;
    K_DIM = W_DIM;
    K_LINE = W_LINE;
    K_GOOD = darkTheme ? gfx->color565(60, 205, 110) : gfx->color565(0, 150, 70);
    K_WARN = darkTheme ? gfx->color565(245, 175, 40) : gfx->color565(205, 125, 0);
    K_BAD = darkTheme ? gfx->color565(235, 85, 75) : gfx->color565(200, 40, 40);
    K_CLOUD = darkTheme ? gfx->color565(120, 128, 142) : gfx->color565(165, 172, 184);
    K_MOON = darkTheme ? gfx->color565(235, 232, 210) : gfx->color565(150, 140, 95);
  }
}

uint16_t skyKindColour(const String &kind) {
  if (skyRed) return K_TEXT;
  bool d = darkTheme;
  if (kind == "moon")      return K_MOON;
  if (kind == "planet")    return d ? gfx->color565(255, 190, 80) : gfx->color565(215, 130, 0);
  if (kind == "galaxy")    return d ? gfx->color565(140, 165, 255) : gfx->color565(60, 90, 220);
  if (kind == "nebula")    return d ? gfx->color565(255, 105, 150) : gfx->color565(205, 40, 100);
  if (kind == "planetary") return d ? gfx->color565(110, 215, 200) : gfx->color565(0, 140, 130);
  return d ? gfx->color565(200, 220, 255) : gfx->color565(70, 110, 170);  // clusters, doubles
}

// A crescent Moon with a star, about 22 x 16 px, centred on (cx, cy).
void drawSkyIcon(int cx, int cy) {
  uint16_t moon = skyRed ? K_MOON : (darkTheme ? gfx->color565(255, 210, 80) : gfx->color565(240, 170, 20));
  uint16_t sparkle = skyRed ? K_TEXT : (darkTheme ? gfx->color565(130, 210, 255) : gfx->color565(40, 130, 230));
  uint16_t pink = skyRed ? K_DIM : gfx->color565(255, 120, 180);
  uint16_t gold = skyRed ? K_DIM : gfx->color565(255, 200, 60);
  gfx->fillCircle(cx + 3, cy, 7, moon);
  gfx->fillCircle(cx + 7, cy - 3, 6, K_CARD);     // cut out: a crescent
  int sx = cx - 8, sy = cy - 4;                    // a four-point sparkle
  gfx->drawFastHLine(sx - 3, sy, 7, sparkle);
  gfx->drawFastVLine(sx, sy - 3, 7, sparkle);
  gfx->fillRect(sx - 1, sy - 1, 3, 3, sparkle);
  gfx->fillRect(cx - 4, cy + 4, 2, 2, gold);       // small stars
  gfx->fillRect(cx - 13, cy + 3, 2, 2, pink);
}

void skyCard(int x) {
  gfx->fillRoundRect(x, K_CARD_Y + 1, K_CARD_W, K_CARD_H, 9, K_SHADOW);
  gfx->fillRoundRect(x, K_CARD_Y, K_CARD_W, K_CARD_H, 9, K_CARD);
}

// The Moon's phase: lit on the right while waxing (as seen from the north).
void drawMoonPhase(int cx, int cy, int r, int illumination, bool waxing) {
  gfx->fillCircle(cx, cy, r, K_LINE);
  float k = 1.0 - 2.0 * illumination / 100.0;  // 1 new, -1 full
  for (int dy = -r; dy <= r; dy++) {
    float w = sqrt((float)(r * r - dy * dy));
    int a = waxing ? (int)round(k * w) : (int)round(-w);
    int b = waxing ? (int)round(w) : (int)round(-k * w);
    if (b > a) gfx->drawFastHLine(cx + a, cy + dy, b - a + 1, K_MOON);
  }
  gfx->drawCircle(cx, cy, r, K_DIM);
}

void showSky(JsonObject doc) {
  String key;
  for (const char *k : {"night", "verdict", "status", "hours", "moon", "details", "note", "items", "empty", "red"}) {
    serializeJson(doc[k], key);
  }
  bool red = doc["red"] | false;
  if (red != skyRed) {
    skyRed = red;
    lastSecondShown = -1;  // the bottom row's colours too
  }
  String place = doc["place"] | "";
  if (place != weatherTitle) {
    weatherTitle = place;
    lastSecondShown = -1;
  }
  if (key == skyKey) return;
  skyKey = key;

  skyPalette(skyRed);
  gfx->fillRect(0, 0, SCREEN_WIDTH, BOTTOM_ROW_Y, K_BG);
  drawSkyTonight(doc, 4);
  drawSkyTargets(doc, 4 + K_CARD_W + 4);
}

void drawSkyTonight(JsonObject doc, int x) {
  const int y = K_CARD_Y, innerW = K_CARD_W - 2 * K_PAD, x0 = x + K_PAD;
  skyCard(x);
  drawTextCentredY(gfx, FONT_PILL, "TONIGHT", x0 + 2, y + 4, 16, K_TEXT);
  JsonObject night = doc["night"];
  if (!night.isNull()) {
    String span = String((const char *)(night["from"] | "")) + "-" + String((const char *)(night["to"] | ""));
    gfx->setFont(FONT_SMALL);
    drawTextCentredY(gfx, FONT_SMALL, span, x + K_CARD_W - K_PAD - 2 - textWidth(gfx, span), y + 4, 16, K_DIM);
  }

  // The verdict, coloured by how good the night looks.
  String status = doc["status"] | "";
  uint16_t vc = status == "clear" ? K_GOOD : status == "partly" ? K_WARN : status == "cloudy" ? K_BAD : K_DIM;
  gfx->setFont(FONT_ROW);
  String verdict = fitText(gfx, doc["verdict"] | "", innerW - 2);
  drawTextCentredY(gfx, FONT_ROW, verdict, x0 + 2, y + 23, 16, vc);

  // Cloud by the hour: taller is cloudier; clear hours in the "good" colour.
  JsonArray hours = doc["hours"].as<JsonArray>();
  int n = hours.size();
  const int top = y + 44, base = y + 72;
  if (n > 0) {
    float slot = (float)innerW / n;
    int bw = max(2, (int)slot - 2);
    for (int i = 0; i < n; i++) {
      JsonObject h = hours[i];
      int cloud = constrain((int)(h["cloud"] | 0), 0, 100);
      int bh = max(2, cloud * (base - top) / 100);
      int bx = x0 + (int)(i * slot);
      gfx->fillRect(bx, base - bh, bw, bh, (h["clear"] | false) ? K_GOOD : K_CLOUD);
    }
    gfx->drawFastHLine(x0, base + 1, innerW, K_LINE);
    gfx->setFont(FONT_SMALL);
    int every = n > 9 ? 3 : 2;
    for (int i = 0; i < n; i += every) {
      String label = hours[i]["h"] | "";
      drawTextCentredY(gfx, FONT_SMALL, label, x0 + (int)(i * slot), base + 3, 10, K_DIM);
    }
  }

  // The Moon.
  JsonObject moon = doc["moon"];
  if (!moon.isNull()) {
    drawMoonPhase(x0 + 9, y + 100, 8, moon["illumination"] | 0, moon["waxing"] | true);
    gfx->setFont(FONT_SMALL);
    String text = fitText(gfx, moon["text"] | "", innerW - 26);
    drawTextCentredY(gfx, FONT_SMALL, text, x0 + 24, y + 94, 12, K_TEXT);
  }

  gfx->setFont(FONT_SMALL);
  String details = fitText(gfx, doc["details"] | "", innerW - 2);
  drawTextCentredY(gfx, FONT_SMALL, details, x0 + 2, y + 115, 11, K_DIM);
  String note = doc["note"] | "";
  if (note.length()) {
    note = fitText(gfx, note, innerW - 2);
    drawTextCentredY(gfx, FONT_SMALL, note, x0 + 2, y + 130, 11, K_WARN);
  }
}

void drawSkyTargets(JsonObject doc, int x) {
  const int y = K_CARD_Y, innerW = K_CARD_W - 2 * K_PAD, x0 = x + K_PAD;
  skyCard(x);
  drawTextCentredY(gfx, FONT_PILL, "TO SHOOT", x0 + 2, y + 4, 16, K_TEXT);
  drawSkyIcon(x + K_CARD_W - K_PAD - 12, y + 12);

  JsonArray items = doc["items"].as<JsonArray>();
  if (items.size() == 0) {
    String empty = doc["empty"] | "Nothing in view tonight";
    gfx->setFont(FONT_MED);
    empty = fitText(gfx, empty, innerW);
    drawTextCentredY(gfx, FONT_MED, empty, x + (K_CARD_W - textWidth(gfx, empty)) / 2, y + 66, 16, K_DIM);
    return;
  }
  // Just the names, brightest first, each with a dot in its kind's colour.
  for (int i = 0; i < 5 && i < (int)items.size(); i++) {
    JsonObject t = items[i];
    int ry = y + 24 + i * 24;
    if (i > 0) gfx->drawFastHLine(x0 + 13, ry - 1, innerW - 13, K_LINE);
    gfx->fillCircle(x0 + 4, ry + 11, 3, skyKindColour(t["kind"] | ""));
    gfx->setFont(FONT_MED);
    String name = fitText(gfx, t["name"] | "", innerW - 14);
    drawTextCentredY(gfx, FONT_MED, name, x0 + 13, ry, 22, K_TEXT);
  }
}
