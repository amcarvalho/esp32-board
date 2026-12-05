// football.ino: Football: a favourite team's next match, or its live
// score / result. One match fills the screen; two share it in rows.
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
