// football.ino: Football: a favourite team's next match, or its live
// score / result. One match fills the screen; two share it in rows.
// Holding BOOT shows each favourite team's league table in turn.
// Part of the board sketch; shared state is declared in board.ino.

// =====================================================================
//                              FOOTBALL
// =====================================================================
const int FB_HEAD_H = 26;

// Black or white text, whichever reads better on a team's colour.
uint16_t textOn(uint16_t c) {
  int r = ((c >> 11) & 31) * 255 / 31, g = ((c >> 5) & 63) * 255 / 63, b = (c & 31) * 255 / 31;
  return (r * 299 + g * 587 + b * 114) / 1000 > 150 ? BLACK : WHITE;
}

// A team's badge: its colour with its three-letter code.
void drawBadge(int cx, int y, int w, int h, JsonObject side, const uint8_t *font) {
  uint16_t colour = hexColour(side["colour"] | "", B_DIM);
  gfx->fillRoundRect(cx - w / 2, y, w, h, 6, colour);
  gfx->drawRoundRect(cx - w / 2, y, w, h, 6, B_LINE);
  gfx->setFont(font);
  String abbr = fitText(gfx, side["abbr"] | "", w - 6);
  drawTextCentredY(gfx, font, abbr, cx - textWidth(gfx, abbr) / 2, y, h, textOn(colour));
}

// The club's logo (from the server) or, without one, its badge.
void drawTeam(int cx, int y, int logoSize, int badgeW, int badgeH, JsonObject side, const uint8_t *font) {
  String logo = side["logo"] | "";
  if (logoSize > 0 && logoSize <= 320 && logo.length() &&
      drawPixels(serverRoot + logo, cx - logoSize / 2, y, logoSize, logoSize, false)) return;
  gfx->fillRect(cx - logoSize / 2, y, logoSize, logoSize, B_BG);  // a half-drawn logo
  drawBadge(cx, y + (logoSize > badgeH ? (logoSize - badgeH) / 2 : 0), badgeW, badgeH, side, font);
}

void centredText(const uint8_t *font, const String &s, int cx, int top, int h, uint16_t colour, int maxW) {
  gfx->setFont(font);
  gfx->setTextSize(1);
  String t = fitText(gfx, s, maxW);
  drawTextCentredY(gfx, font, t, cx - textWidth(gfx, t) / 2, top, h, colour);
}

// Top line of a match: competition on the left; on the right a red LIVE
// pill with the minute, FT, or the day of the next match.
void drawMatchHead(JsonObject m, int y, int h, const uint8_t *pillFont) {
  String status = m["status"] | "next";
  String right = status == "next" ? String(m["day"] | "") : String(m["clock"] | "");
  if (status == "live" && right != "LIVE") right = "LIVE " + right;
  gfx->setFont(pillFont);
  int rw = textWidth(gfx, right);
  int rx = SCREEN_WIDTH - 8 - rw;
  if (status == "next") {
    drawTextCentredY(gfx, pillFont, right, rx, y, h, B_TEXT);
  } else {
    uint16_t bg = status == "live" ? gfx->color565(210, 30, 30) : B_LINE;
    gfx->fillRoundRect(rx - 6, y + 3, rw + 12, h - 6, 4, bg);
    drawTextCentredY(gfx, pillFont, right, rx, y, h, status == "live" ? WHITE : B_TEXT);
  }
  gfx->setFont(FONT_SMALL);
  String comp = fitText(gfx, m["comp"] | "", rx - 24);
  drawTextCentredY(gfx, FONT_SMALL, comp, 8, y, h, B_DIM);
}

// The middle: the score while playing or after, else the kick-off time.
String matchCentre(JsonObject m) {
  String status = m["status"] | "next";
  if (status == "next") return m["time"] | "";
  return String(m["home"]["score"] | "") + " - " + String(m["away"]["score"] | "");
}

void drawOneMatch(JsonObject m, int logo) {
  drawMatchHead(m, 2, FB_HEAD_H - 2, FONT_PILL);
  // Logos (or badges) with the names under them; time or score between.
  const int y = logo ? 32 : 38, h = logo ? logo : 50;
  drawTeam(64, y, logo, 96, 50, m["home"], FONT_HUGE);
  drawTeam(SCREEN_WIDTH - 64, y, logo, 96, 50, m["away"], FONT_HUGE);
  centredText(FONT_NOTE_S, m["home"]["name"] | "", 64, y + h + 4, 18, B_TEXT, 120);
  centredText(FONT_NOTE_S, m["away"]["name"] | "", SCREEN_WIDTH - 64, y + h + 4, 18, B_TEXT, 120);
  String status = m["status"] | "next";
  if (status == "next") {
    centredText(FONT_SMALL, "Kick-off", SCREEN_WIDTH / 2, y + h / 2 - 22, 14, B_DIM, 90);
    centredText(FONT_HUGE, matchCentre(m), SCREEN_WIDTH / 2, y + h / 2 - 8, 30, B_TEXT, 100);
  } else {
    centredText(FONT_TEMP, matchCentre(m), SCREEN_WIDTH / 2, y, h, status == "live" ? B_DUE : B_TEXT, 100);
  }
  String last = m["last"] | "";
  if (last.length()) {
    gfx->drawFastHLine(8, 126, SCREEN_WIDTH - 16, B_LINE);
    centredText(FONT_SMALL, last, SCREEN_WIDTH / 2, 130, 18, B_DIM, SCREEN_WIDTH - 16);
  }
}

void drawMatchRow(JsonObject m, int top, int logo) {
  drawMatchHead(m, top, 20, FONT_PILL_SM);
  // Logos (or badges) at the sides with the names under them; time or score between.
  const int y = top + 20, h = logo ? logo : 30, cx = 64;
  drawTeam(cx, y, logo, 70, 30, m["home"], FONT_BIG);
  drawTeam(SCREEN_WIDTH - cx, y, logo, 70, 30, m["away"], FONT_BIG);
  centredText(FONT_SMALL, m["home"]["name"] | "", cx, y + h + 1, 14, B_TEXT, 120);
  centredText(FONT_SMALL, m["away"]["name"] | "", SCREEN_WIDTH - cx, y + h + 1, 14, B_TEXT, 120);
  String status = m["status"] | "next";
  centredText(FONT_HUGE, matchCentre(m), SCREEN_WIDTH / 2, y, h, status == "live" ? B_DUE : B_TEXT, 100);
}

void showFootball(JsonArray items, const String &layout, const String &note, int logo) {
  String key = layout + "|" + note;
  for (JsonObject m : items) {
    key += "|" + String(m["status"] | "") + String(m["comp"] | "") + String(m["day"] | "") + String(m["time"] | "") +
           String(m["clock"] | "") + String(m["last"] | "") + String(m["home"]["abbr"] | "") +
           String(m["home"]["score"] | "") + String(m["away"]["abbr"] | "") + String(m["away"]["score"] | "");
  }
  if (key == footballKey) return;  // already on screen
  footballKey = key;
  footballTable = false;

  gfx->fillRect(0, 0, SCREEN_WIDTH, BOTTOM_ROW_Y, B_BG);
  if (items.size() == 0) {
    showMessage(note.length() ? note : String("No matches coming up"), B_TEXT);
    return;
  }
  if (layout == "two" && items.size() > 1) {
    drawMatchRow(items[0], 2, logo);
    gfx->drawFastHLine(8, 78, SCREEN_WIDTH - 16, B_LINE);
    drawMatchRow(items[1], 80, logo);
  } else {
    drawOneMatch(items[0], logo);
  }
}

// A league table: the whole of it in two columns (top half left, bottom
// half right: rank, name, matches played, points), the team's row in its
// club colour, a coloured mark for the European / relegation places. "1/2"
// top right: which of the favourite teams' tables this is.
void showFootballTable(JsonObject doc) {
  String key;
  serializeJson(doc["table"]["all"], key);
  key += String(doc["title"] | "") + String(doc["page"] | "") + String(doc["note"] | "");
  footballTable = true;
  if (key == footballKey) return;
  footballKey = key;

  gfx->fillRect(0, 0, SCREEN_WIDTH, BOTTOM_ROW_Y, B_BG);
  const int colW = SCREEN_WIDTH / 2, headH = 18;
  const int xName = 25, xMP = colW - 30, xPts = colW - 8;  // within a column
  auto right = [](const uint8_t *font, const String &s, int x, int y, int h, uint16_t c) {
    gfx->setFont(font);
    drawTextCentredY(gfx, font, s, x - textWidth(gfx, s), y, h, c);
  };

  // Header: the league on the left; the page and column names on the right.
  gfx->setFont(FONT_PILL);
  String title = fitText(gfx, doc["title"] | "League table", xMP - 18 - 6);
  drawTextCentredY(gfx, FONT_PILL, title, 6, 0, headH, B_TEXT);
  for (int c = 0; c < 2; c++) {
    right(FONT_SMALL, "MP", c * colW + xMP, 2, headH - 2, B_DIM);
    right(FONT_SMALL, "Pts", c * colW + xPts, 2, headH - 2, B_DIM);
  }
  String page = doc["page"] | "";
  gfx->setFont(FONT_SMALL);
  drawTextCentredY(gfx, FONT_SMALL, page, colW + 6, 2, headH - 2, B_DIM);
  gfx->drawFastHLine(4, headH, SCREEN_WIDTH - 8, B_LINE);

  JsonArray rows = doc["table"]["all"].as<JsonArray>();
  if (rows.isNull() || rows.size() == 0) {
    String note = doc["note"] | "No table just now";
    gfx->setFont(FONT_MED);
    note = fitText(gfx, note, SCREEN_WIDTH - 20);
    drawTextCentredY(gfx, FONT_MED, note, (SCREEN_WIDTH - textWidth(gfx, note)) / 2, 70, 20, B_DIM);
    return;
  }
  gfx->drawFastVLine(colW, headH + 3, BOTTOM_ROW_Y - headH - 5, B_LINE);

  // The club's colour, unless it would vanish into the background (black
  // on dark, white on light): then a grey.
  String me = doc["table"]["team"] | "";
  uint16_t club = hexColour(doc["table"]["colour"] | "", B_LINE);
  int r8 = ((club >> 11) & 31) * 255 / 31, g8 = ((club >> 5) & 63) * 255 / 63, b8 = (club & 31) * 255 / 31;
  int lum = (r8 * 299 + g8 * 587 + b8 * 114) / 1000;
  if (darkTheme ? lum < 45 : lum > 215) club = darkTheme ? gfx->color565(70, 74, 84) : gfx->color565(200, 204, 212);

  int n = rows.size(), perCol = (n + 1) / 2;
  int rowH = min(16, (BOTTOM_ROW_Y - headH - 3) / perCol);
  for (int i = 0; i < n; i++) {
    JsonArray r = rows[i];
    int x = (i < perCol ? 0 : colW), y = headH + 2 + (i % perCol) * rowH;
    bool mine = me == String(r[0] | "");
    uint16_t fg = B_TEXT, dim = B_DIM;
    if (mine) {
      gfx->fillRoundRect(x + 2, y, colW - 4, rowH, 3, club);
      fg = dim = textOn(club);
    }
    String zone = r[5] | "";
    if (zone.length()) gfx->fillRect(x + 3, y + 2, 2, rowH - 4, hexColour(zone, B_DIM));
    const uint8_t *font = mine ? FONT_PILL_SM : FONT_SMALL;
    right(font, String((int)(r[1] | 0)), x + 20, y, rowH, dim);
    gfx->setFont(font);
    String name = fitText(gfx, r[2] | "", xMP - 18 - xName);
    drawTextCentredY(gfx, font, name, x + xName, y, rowH, fg);
    right(font, String((int)(r[3] | 0)), x + xMP, y, rowH, dim);
    right(FONT_PILL_SM, String((int)(r[4] | 0)), x + xPts, y, rowH, fg);
  }
}
