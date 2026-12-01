// weather.ino: Weather display (white): today and tomorrow cards with drawn icons
// and the what-to-wear pill.
// Part of the board sketch; shared state is declared in board.ino.

// =====================================================================
//                              WEATHER
// =====================================================================
const int W_CARD_Y = 3;
const int W_CARD_H = 148;
const int W_CARD_W = 154;
const int W_PAD    = 7;

void showWeather(JsonArray items, const String &title) {
  String key;
  serializeJson(items, key);
  key += title;
  if (title != weatherTitle) {
    weatherTitle = title;
    lastSecondShown = -1;  // bottom row shows the place name
  }
  if (key == weatherKey) return;  // nothing changed: don't redraw
  weatherKey = key;

  gfx->fillRect(0, 0, SCREEN_WIDTH, BOTTOM_ROW_Y, W_BG);
  if (items.size() == 0) {
    showMessage("No forecast available", W_DIM);
    return;
  }
  for (int i = 0; i < 2 && i < (int)items.size(); i++) {
    drawWeatherCard(items[i].as<JsonObject>(), 4 + i * (W_CARD_W + 4));
  }
}

String deg(int t) { return String(t) + DEG; }

// Pill colour from the clothing tip: cold blue -> warm orange.
uint16_t wearColour(const String &wear) {
  if (wear.startsWith("Warm coat"))   return gfx->color565(70, 110, 230);
  if (wear.startsWith("Coat"))        return gfx->color565(40, 130, 210);
  if (wear.startsWith("Jacket"))      return gfx->color565(20, 145, 150);
  if (wear.startsWith("Light layer")) return gfx->color565(50, 155, 85);
  return gfx->color565(225, 130, 35);  // T-shirt
}

void drawWeatherCard(JsonObject d, int x) {
  const int y = W_CARD_Y;
  const int innerW = W_CARD_W - 2 * W_PAD;
  bool focus = d["focus"] | false;

  gfx->fillRoundRect(x, y + 1, W_CARD_W, W_CARD_H, 9, W_SHADOW);
  gfx->fillRoundRect(x, y, W_CARD_W, W_CARD_H, 9, W_CARD);
  if (focus) {
    gfx->drawRoundRect(x, y, W_CARD_W, W_CARD_H, 9, W_FOCUS);
    gfx->drawRoundRect(x + 1, y + 1, W_CARD_W - 2, W_CARD_H - 2, 8, W_FOCUS);
  }

  // Header: "TODAY" ... "Sun 29"
  String label = d["label"] | "";
  label.toUpperCase();
  drawTextCentredY(gfx, FONT_PILL, label, x + W_PAD + 2, y + 4, 16, focus ? W_FOCUS : W_TEXT);
  String day = d["day"] | "";
  gfx->setFont(FONT_SMALL);
  drawTextCentredY(gfx, FONT_SMALL, day, x + W_CARD_W - W_PAD - 2 - textWidth(gfx, day), y + 4, 16, W_DIM);

  // Icon, high and low.
  drawWeatherIcon(d["icon"] | "cloud", x + W_PAD + 19, y + 40, 36);
  String high = deg(d["high"] | 0);
  int tx = x + W_PAD + 44;
  drawTextCentredY(gfx, FONT_TEMP, high, tx, y + 24, 32, W_HIGH);
  gfx->setFont(FONT_TEMP);
  tx += textWidth(gfx, high) + 5;
  drawTextCentredY(gfx, FONT_TEMP_LOW, deg(d["low"] | 0), tx, y + 32, 24, W_LOW);

  // Summary.
  gfx->setFont(FONT_MED);
  String summary = fitText(gfx, d["summary"] | "", innerW);
  drawTextCentredY(gfx, FONT_MED, summary, x + W_PAD, y + 59, 12, W_TEXT);

  // Rain (left) and wind (right).
  int chance = d["rain_chance"] | 0;
  String rain = "Rain " + String(chance) + "%";
  drawTextCentredY(gfx, FONT_SMALL, rain, x + W_PAD, y + 73, 10, chance >= 30 ? W_RAIN : W_DIM);
  String wind = "Wind " + String((int)(d["wind"] | 0)) + " km/h";
  gfx->setFont(FONT_SMALL);
  drawTextCentredY(gfx, FONT_SMALL, wind, x + W_CARD_W - W_PAD - textWidth(gfx, wind), y + 73, 10, W_DIM);

  gfx->drawFastHLine(x + W_PAD, y + 87, innerW, W_LINE);

  // Morning / afternoon / evening.
  const char *short_labels[] = {"Morn", "Aft", "Eve"};
  JsonArray parts = d["parts"].as<JsonArray>();
  int colW = innerW / 3;
  for (int i = 0; i < 3 && i < (int)parts.size(); i++) {
    JsonObject p = parts[i];
    int cx = x + W_PAD + i * colW;
    drawTextCentredY(gfx, FONT_SMALL, short_labels[i], cx + 2, y + 92, 9, W_DIM);
    drawWeatherIcon(p["icon"] | "cloud", cx + 10, y + 113, 19);
    if (!p["temp"].isNull()) {
      drawTextCentredY(gfx, FONT_PART, deg(p["temp"].as<int>()), cx + 22, y + 105, 16, W_TEXT);
    }
  }

  // What to wear.
  String wear = d["wear"] | "";
  const int pillY = y + 127, pillH = 18;
  gfx->fillRoundRect(x + W_PAD, pillY, innerW, pillH, pillH / 2, wearColour(wear));
  const uint8_t *font = FONT_PILL;
  gfx->setFont(font);
  if (textWidth(gfx, wear) > innerW - 12) { font = FONT_PILL_SM; gfx->setFont(font); }
  wear = fitText(gfx, wear, innerW - 12);
  drawTextCentredY(gfx, font, wear, x + W_PAD + (innerW - textWidth(gfx, wear)) / 2, pillY, pillH, WHITE);
}

// ---------- icons, drawn from shapes; size is roughly the width ----------
const uint16_t ICON_SUN   = 0xFD60;  // deep yellow, visible on light grey
const uint16_t ICON_DROP  = 0x2C7D;  // blue

void drawSun(int cx, int cy, float k) {
  for (int a = 0; a < 8; a++) {
    float ang = a * PI / 4;
    gfx->drawLine(cx + cos(ang) * 11 * k, cy + sin(ang) * 11 * k,
                  cx + cos(ang) * 15 * k, cy + sin(ang) * 15 * k, ICON_SUN);
  }
  gfx->fillCircle(cx, cy, 8 * k, ICON_SUN);
}

void drawCloud(int cx, int cy, float k, uint16_t colour) {
  gfx->fillCircle(cx - 7 * k, cy + 2 * k, 6 * k, colour);
  gfx->fillCircle(cx + 1 * k, cy - 3 * k, 8.5 * k, colour);
  gfx->fillCircle(cx + 9 * k, cy + 2 * k, 6 * k, colour);
  gfx->fillRect(cx - 7 * k, cy + 2 * k, 16 * k, 6 * k + 1, colour);
}

void drawWeatherIcon(const String &kind, int cx, int cy, int size) {
  float k = size / 34.0;
  uint16_t cloud = W_CLOUD;
  uint16_t darkCloud = W_CLOUD_DARK;

  if (kind == "sun") {
    drawSun(cx, cy, k * 1.1);
  } else if (kind == "partly") {
    drawSun(cx + 5 * k, cy - 6 * k, k * 0.8);
    drawCloud(cx - 2 * k, cy + 4 * k, k * 0.9, cloud);
  } else if (kind == "fog") {
    for (int i = 0; i < 4; i++) {
      int w = (i % 2 ? 22 : 28) * k;
      gfx->fillRoundRect(cx - w / 2, cy - 9 * k + i * 6 * k, w, max(2, (int)(2.5 * k)), 1, cloud);
    }
  } else if (kind == "rain" || kind == "drizzle" || kind == "snow" || kind == "storm") {
    drawCloud(cx, cy - 4 * k, k, kind == "storm" ? darkCloud : cloud);
    for (int i = -1; i <= 1; i++) {
      int dx = cx + i * 7 * k, dy = cy + 9 * k;
      if (kind == "rain") {
        gfx->drawLine(dx + 2 * k, dy, dx - 1 * k, dy + 6 * k, ICON_DROP);
        gfx->drawLine(dx + 2 * k + 1, dy, dx - 1 * k + 1, dy + 6 * k, ICON_DROP);
      } else if (kind == "drizzle") {
        gfx->fillCircle(dx, dy + 3 * k, max(1, (int)(1.3 * k)), ICON_DROP);
      } else if (kind == "snow") {
        int r = max(2, (int)(2.5 * k));
        gfx->drawLine(dx - r, dy + 3 * k, dx + r, dy + 3 * k, W_SNOW);
        gfx->drawLine(dx, dy + 3 * k - r, dx, dy + 3 * k + r, W_SNOW);
      }
    }
    if (kind == "storm") {
      gfx->fillTriangle(cx + 1 * k, cy + 3 * k, cx + 6 * k, cy + 3 * k, cx - 2 * k, cy + 12 * k, ICON_SUN);
      gfx->fillTriangle(cx - 1 * k, cy + 9 * k, cx + 5 * k, cy + 9 * k, cx - 3 * k, cy + 17 * k, ICON_SUN);
    }
  } else {  // cloud
    drawCloud(cx, cy, k * 1.05, cloud);
  }
}
