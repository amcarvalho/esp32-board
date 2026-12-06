// invest.ino: Investments: a Trading 212 account (what it's worth, its
// return, today's change, cash) and its biggest holdings. The server does
// the sums and sends text; amounts are "" when the owner hides them. Same
// cards and palette as Sky tonight (sky.ino).
// Part of the board sketch; shared state is declared in board.ino.

// A small rising chart, 20 x 14 px centred on (cx, cy).
void drawInvestIcon(int cx, int cy) {
  gfx->drawFastVLine(cx - 10, cy - 7, 15, K_DIM);   // the axes
  gfx->drawFastHLine(cx - 10, cy + 7, 21, K_DIM);
  const uint16_t bars[] = {gfx->color565(40, 200, 200), gfx->color565(70, 140, 255), gfx->color565(170, 110, 255)};
  for (int i = 0; i < 3; i++) {
    int h = 4 + i * 3;
    gfx->fillRect(cx - 7 + i * 6, cy + 7 - h, 4, h, bars[i]);
  }
  uint16_t up = darkTheme ? gfx->color565(60, 225, 110) : gfx->color565(0, 170, 70);
  const int xs[] = {-9, -3, 1, 8}, ys[] = {1, -3, -1, -7};
  for (int i = 0; i < 3; i++) {
    for (int t = 0; t < 2; t++) gfx->drawLine(cx + xs[i], cy + ys[i] + t, cx + xs[i + 1], cy + ys[i + 1] + t, up);
  }
  gfx->fillTriangle(cx + 10, cy - 9, cx + 4, cy - 8, cx + 9, cy - 3, up);  // the arrowhead
}

uint16_t investColour(JsonVariant up) {
  if (up.isNull()) return K_DIM;
  return (up | false) ? K_GOOD : K_BAD;
}

// "Return" over "+£1,234.56  +11.1%" (or just the % with amounts hidden).
void drawInvestRow(int x0, int y, int w, const String &label, const String &amount, const String &pct, uint16_t c) {
  gfx->setFont(FONT_SMALL);
  drawTextCentredY(gfx, FONT_SMALL, label, x0, y, 14, K_DIM);
  String line = amount.length() ? amount + "  " + pct : pct;
  gfx->setFont(FONT_NOTE_S);
  const uint8_t *font = textWidth(gfx, line) > w ? FONT_NOTE_XS : FONT_NOTE_S;
  gfx->setFont(font);
  drawTextCentredY(gfx, font, fitText(gfx, line, w), x0, y + 14, 18, c);
}

void showInvest(JsonObject doc) {
  String key;
  for (const char *k : {"value", "return", "return_pct", "up", "today", "today_pct", "today_up", "today_label",
                        "cash", "hidden", "items", "note", "count"}) {
    serializeJson(doc[k], key);
  }
  String title = doc["title"] | "Trading 212";
  if (title != weatherTitle) {
    weatherTitle = title;  // the bottom row: "Trading 212 · Update in 9s"
    lastSecondShown = -1;
  }
  if (key == investKey) return;
  investKey = key;

  skyPalette(false);
  gfx->fillRect(0, 0, SCREEN_WIDTH, BOTTOM_ROW_Y, K_BG);
  JsonArray items = doc["items"].as<JsonArray>();
  bool hidden = doc["hidden"] | false;
  String value = doc["value"] | "";
  bool haveFigures = !doc["return_pct"].isNull();
  const int y = K_CARD_Y;

  // Left: the account.
  int x = 4, x0 = x + K_PAD + 2, innerW = K_CARD_W - 2 * K_PAD - 2;
  skyCard(x);
  drawTextCentredY(gfx, FONT_PILL, hidden ? "RETURN" : "PORTFOLIO", x0, y + 4, 16, K_TEXT);
  if (!haveFigures) {
    gfx->setFont(FONT_MED);
    String note = doc["note"] | "Nothing to show yet";
    std::vector<String> lines = wrapText(gfx, note, innerW - 2);
    int ly = y + 34;
    for (size_t i = 0; i < lines.size() && i < 5; i++, ly += 18) {
      drawTextCentredY(gfx, FONT_MED, lines[i], x0, ly, 18, K_DIM);
    }
  } else {
    // The big number: the account's value, or its return with amounts hidden.
    String big = hidden ? String((const char *)(doc["return_pct"] | "")) : value;
    uint16_t bc = hidden ? investColour(doc["up"]) : K_TEXT;
    const uint8_t *font = FONT_TEMP;
    gfx->setFont(font);
    if (textWidth(gfx, big) > innerW) { font = FONT_NOTE_L; gfx->setFont(font); }
    if (textWidth(gfx, big) > innerW) { font = FONT_NOTE_M; gfx->setFont(font); }
    drawTextCentredY(gfx, font, big, x0, y + 22, 28, bc);

    int ry = y + 56;
    if (!hidden) {
      drawInvestRow(x0, ry, innerW, "Return", doc["return"] | "", doc["return_pct"] | "", investColour(doc["up"]));
      ry += 36;
    }
    drawInvestRow(x0, ry, innerW, doc["today_label"] | "Today", doc["today"] | "", doc["today_pct"] | "",
                  investColour(doc["today_up"]));
    ry += 38;
    String foot;
    if (!hidden && String((const char *)(doc["cash"] | "")).length()) foot = "Cash " + String((const char *)(doc["cash"] | ""));
    else foot = String((int)(doc["count"] | 0)) + " holdings";
    gfx->setFont(FONT_SMALL);
    drawTextCentredY(gfx, FONT_SMALL, fitText(gfx, foot, innerW), x0, ry, 14, K_DIM);
  }

  // Right: the biggest holdings.
  x = 4 + K_CARD_W + 4;
  x0 = x + K_PAD + 2;
  skyCard(x);
  drawTextCentredY(gfx, FONT_PILL, "HOLDINGS", x0, y + 4, 16, K_TEXT);
  drawInvestIcon(x + K_CARD_W - K_PAD - 12, y + 12);
  if (items.size() == 0) {
    if (!haveFigures) return;  // the note on the left says it all
    gfx->setFont(FONT_MED);
    String none = fitText(gfx, doc["note"] | "No holdings yet", innerW);
    drawTextCentredY(gfx, FONT_MED, none, x + (K_CARD_W - textWidth(gfx, none)) / 2, y + 66, 16, K_DIM);
    return;
  }
  for (int i = 0; i < 4 && i < (int)items.size(); i++) {
    JsonObject p = items[i];
    int py = y + 26 + i * 30;
    if (i > 0) gfx->drawFastHLine(x0, py - 3, innerW, K_LINE);
    String pct = p["return_pct"] | "";
    gfx->setFont(FONT_PILL_SM);
    int pw = textWidth(gfx, pct);
    drawTextCentredY(gfx, FONT_PILL_SM, pct, x0 + innerW - pw, py, 14, investColour(p["up"]));
    String name = fitText(gfx, p["name"] | "", innerW - pw - 6);
    drawTextCentredY(gfx, FONT_PILL_SM, name, x0, py, 14, K_TEXT);
    String amount = p["value"] | "";
    String weight = p["weight"] | "";
    String line = amount.length() ? amount + "  \xC2\xB7  " + weight : weight + " of the portfolio";
    gfx->setFont(FONT_SMALL);
    drawTextCentredY(gfx, FONT_SMALL, fitText(gfx, line, innerW), x0, py + 13, 13, K_DIM);
  }
}
