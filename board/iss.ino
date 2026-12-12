// iss.ino: ISS passes: the next pass the space station can be seen from
// here (when, where it rises and sets, how high and bright, and whether
// the sky should be clear) and the ones after it. Same cards and palette
// as Sky tonight (sky.ino), night vision included.
// Part of the board sketch; shared state is declared in board.ino.

// A satellite, 30 x 16 px centred on (cx, cy): a body with an antenna and
// a solar panel either side, the panels lined into cells.
void drawIssIcon(int cx, int cy) {
  uint16_t panel = skyRed ? K_DIM : (darkTheme ? gfx->color565(40, 110, 235) : gfx->color565(30, 90, 210));
  uint16_t cell = skyRed ? K_LINE : (darkTheme ? gfx->color565(140, 195, 255) : gfx->color565(150, 195, 250));
  uint16_t body = skyRed ? K_TEXT : (darkTheme ? gfx->color565(225, 230, 240) : gfx->color565(140, 146, 158));
  uint16_t gold = skyRed ? K_DIM : gfx->color565(255, 160, 40);
  uint16_t light = skyRed ? K_TEXT : gfx->color565(255, 60, 60);
  gfx->drawFastHLine(cx - 6, cy, 13, body);                        // the arms
  for (int side : {-1, 1}) {
    int px = side < 0 ? cx - 15 : cx + 6;
    gfx->fillRect(px, cy - 3, 10, 7, panel);
    for (int k = 3; k < 10; k += 3) gfx->drawFastVLine(px + k, cy - 3, 7, cell);  // cells
    gfx->drawFastHLine(px, cy, 10, cell);
  }
  gfx->fillRoundRect(cx - 3, cy - 4, 7, 9, 2, body);              // the body
  gfx->fillRect(cx - 2, cy - 1, 5, 3, gold);                       // a gold module
  gfx->drawFastVLine(cx, cy - 8, 4, body);                         // the antenna
  gfx->fillCircle(cx, cy - 8, 1, light);                           // its light
}

uint16_t issCloudColour(JsonObject p) {
  if (p["clear"].isNull()) return K_DIM;
  return (p["clear"] | false) ? K_GOOD : K_BAD;
}

void showIss(JsonObject doc) {
  String key = jsonKey(doc, {"items", "next", "note", "red"});
  bool red = doc["red"] | false;
  if (red != skyRed) {
    skyRed = red;
    lastSecondShown = -1;
  }
  String place = doc["place"] | "";
  if (place != weatherTitle) {
    weatherTitle = place;
    lastSecondShown = -1;
  }
  if (key == screenKey) return;
  screenKey = key;

  skyPalette(skyRed);
  gfx->fillRect(0, 0, SCREEN_WIDTH, BOTTOM_ROW_Y, K_BG);
  JsonArray items = doc["items"].as<JsonArray>();
  const int y = K_CARD_Y;

  // Left: the next pass.
  int x = 4, x0 = x + K_PAD, innerW = K_CARD_W - 2 * K_PAD;
  skyCard(x);
  drawTextCentredY(gfx, FONT_PILL, "NEXT PASS", x0 + 2, y + 4, 16, K_TEXT);
  if (items.size() == 0) {
    gfx->setFont(FONT_MED);
    String note = doc["note"] | "No passes coming up";
    std::vector<String> lines = wrapText(gfx, note, innerW - 4);
    int ly = y + 40;
    for (size_t i = 0; i < lines.size() && i < 4; i++, ly += 18) {
      drawTextCentredY(gfx, FONT_MED, lines[i], x0 + 2, ly, 18, K_DIM);
    }
  } else {
    JsonObject p = items[0];
    // "Tonight" or "Tomorrow" when it's that close, else the date ("Fri 11 Dec").
    // The server's day is a weekday name further out; older servers send no date.
    String day = p["day"] | "";
    String date = p["date"] | "";
    if (!date.length() || !date.startsWith(day)) date = day;
    gfx->setFont(FONT_NOTE_S);
    drawTextCentredY(gfx, FONT_NOTE_S, fitText(gfx, date, innerW - 2), x0 + 2, y + 24, 18, K_TEXT);

    // Then the time, big, with when it ends beside it.
    String t = p["time"] | "";
    gfx->setFont(FONT_TEMP);
    int tw = textWidth(gfx, t);
    drawTextCentredY(gfx, FONT_TEMP, t, x0 + 2, y + 44, 30, K_TEXT);
    String end = "to " + String((const char *)(p["end"] | ""));
    gfx->setFont(FONT_SMALL);
    drawTextCentredY(gfx, FONT_SMALL, end, x0 + 2 + tw + 8, y + 56, 16, K_DIM);

    // How long until it starts.
    String status = doc["next"]["status"] | "later";
    String in = doc["next"]["in"] | "";
    uint16_t wc = status == "now" ? K_GOOD : status == "soon" ? K_WARN : K_DIM;
    gfx->setFont(FONT_PILL_SM);
    drawTextCentredY(gfx, FONT_PILL_SM, fitText(gfx, in, innerW - 2), x0 + 2, y + 76, 16, wc);

    gfx->drawFastHLine(x0 + 2, y + 98, innerW - 4, K_LINE);

    // The details, quietly: where it crosses, how high and bright; then the sky.
    String mag = p["mag"] | "";
    String detail = String((const char *)(p["from"] | "")) + " to " + String((const char *)(p["to"] | "")) +
                    "  \xC2\xB7  up to " + String((int)(p["alt"] | 0)) + "\xC2\xB0";
    if (mag.length()) detail += "  \xC2\xB7  mag " + mag;
    gfx->setFont(FONT_SMALL);
    if (textWidth(gfx, detail) > innerW - 2 && mag.length()) detail = detail.substring(0, detail.lastIndexOf("  \xC2\xB7  mag"));
    drawTextCentredY(gfx, FONT_SMALL, fitText(gfx, detail, innerW - 2), x0 + 2, y + 104, 14, K_DIM);

    String cloud;
    if (p["clear"].isNull()) cloud = "No cloud forecast yet";
    else cloud = String((p["clear"] | false) ? "Clear" : "Cloudy") + " (" + String((int)(p["cloud"] | 0)) + "% cloud)";
    gfx->setFont(FONT_SMALL);
    drawTextCentredY(gfx, FONT_SMALL, fitText(gfx, cloud, innerW - 2), x0 + 2, y + 122, 14, issCloudColour(p));
  }

  // Right: the passes after it.
  x = 4 + K_CARD_W + 4;
  x0 = x + K_PAD;
  skyCard(x);
  drawTextCentredY(gfx, FONT_PILL, "AFTER THAT", x0 + 2, y + 4, 16, K_TEXT);
  drawIssIcon(x + K_CARD_W - K_PAD - 16, y + 12);
  if (items.size() < 2) {
    if (items.size() == 0) return;  // the note on the left says it all
    gfx->setFont(FONT_MED);
    String none = "Nothing else in 3 days";
    none = fitText(gfx, none, innerW);
    drawTextCentredY(gfx, FONT_MED, none, x + (K_CARD_W - textWidth(gfx, none)) / 2, y + 66, 16, K_DIM);
    return;
  }
  for (int i = 1; i < 4 && i < (int)items.size(); i++) {
    JsonObject p = items[i];
    int ry = y + 24 + (i - 1) * 40;
    if (i > 1) gfx->drawFastHLine(x0, ry - 2, innerW, K_LINE);
    String head = String((const char *)(p["day"] | "")) + " " + String((const char *)(p["time"] | ""));
    gfx->setFont(FONT_PILL_SM);
    drawTextCentredY(gfx, FONT_PILL_SM, fitText(gfx, head, innerW - 16), x0 + 2, ry, 18, K_TEXT);
    gfx->fillCircle(x + K_CARD_W - K_PAD - 5, ry + 9, 4, issCloudColour(p));
    String line = String((const char *)(p["from"] | "")) + " to " + String((const char *)(p["to"] | "")) +
                  "  \xC2\xB7  " + String((int)(p["alt"] | 0)) + "\xC2\xB0";
    gfx->setFont(FONT_SMALL);
    drawTextCentredY(gfx, FONT_SMALL, fitText(gfx, line, innerW - 2), x0 + 2, ry + 18, 16, K_DIM);
  }
}
