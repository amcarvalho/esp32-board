// football.ino: Football: a favourite team's next match, or its live
// score / result. One match fills the screen; two share it in rows.
// Holding BOOT shows the match's stats while it's on (or just finished),
// then each favourite team's league table in turn.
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
  footballLive = false;
  for (JsonObject m : items) {
    String st = m["status"] | "";
    if (st == "live" || st == "result") footballLive = true;
  }
  if (key == footballKey) return;  // already on screen
  footballKey = key;
  footballTable = footballStats = false;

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

// A club's colour, made lighter (dark screen) or darker (light screen) if
// it would vanish into the background: Porto's dark blue becomes a
// lighter blue, black a mid grey.
uint16_t clubColour(const String &hex) {
  uint16_t club = hexColour(hex, gfx->color565(128, 128, 128));
  int r8 = ((club >> 11) & 31) * 255 / 31, g8 = ((club >> 5) & 63) * 255 / 63, b8 = (club & 31) * 255 / 31;
  int lum = (r8 * 299 + g8 * 587 + b8 * 114) / 1000;
  if (darkTheme && lum < 60) club = gfx->color565((r8 + 255) / 2, (g8 + 255) / 2, (b8 + 255) / 2);
  else if (!darkTheme && lum > 200) club = gfx->color565(r8 / 2, g8 / 2, b8 / 2);
  return club;
}

// A match's stats: the badges and score on top (the minute or FT under
// it), then a row for each stat (home on the left, away on the right, a
// bar for each in its club colour, its length that side's share), and the
// goals along the bottom.
void showFootballStats(JsonObject doc) {
  String key = jsonKey(doc, {"stats", "note", "title"});
  footballStats = true;
  footballTable = false;
  footballLive = true;
  if (key == footballKey) return;
  footballKey = key;

  gfx->fillRect(0, 0, SCREEN_WIDTH, BOTTOM_ROW_Y, B_BG);
  JsonObject st = doc["stats"];
  JsonObject home = st["home"], away = st["away"];
  bool live = String(st["status"] | "") == "live";

  // Top: badges at the sides, the score between, the minute under it.
  drawBadge(34, 4, 56, 24, home, FONT_PILL);
  drawBadge(SCREEN_WIDTH - 34, 4, 56, 24, away, FONT_PILL);
  String score = String(home["score"] | "") + " - " + String(away["score"] | "");
  centredText(FONT_HUGE, score, SCREEN_WIDTH / 2, 0, 26, live ? B_DUE : B_TEXT, 120);
  String clk = st["clock"] | "";
  if (live && clk != "LIVE") clk = "LIVE " + clk;
  centredText(FONT_PILL_SM, clk, SCREEN_WIDTH / 2, 25, 11, live ? gfx->color565(230, 50, 50) : B_DIM, 120);
  gfx->drawFastHLine(4, 38, SCREEN_WIDTH - 8, B_LINE);

  JsonArray rows = st["rows"].as<JsonArray>();
  if (rows.isNull() || rows.size() == 0) {
    centredText(FONT_MED, doc["note"] | "No stats yet", SCREEN_WIDTH / 2, 80, 20, B_DIM, SCREEN_WIDTH - 20);
    return;
  }

  // The goals, if any, take the last line.
  JsonArray hg = st["goals"]["home"].as<JsonArray>(), ag = st["goals"]["away"].as<JsonArray>();
  bool goals = hg.size() + ag.size() > 0;
  const int top = 41, bottom = goals ? BOTTOM_ROW_Y - 17 : BOTTOM_ROW_Y - 2;
  int n = rows.size(), rowH = min(16, (bottom - top) / n);
  uint16_t hc = clubColour(home["colour"] | ""), ac = clubColour(away["colour"] | "");
  const int barW = 84, labelW = 64, cx = SCREEN_WIDTH / 2;
  for (int i = 0; i < n; i++) {
    JsonArray r = rows[i];
    int y = top + i * rowH;
    int hv = r[3] | 0, av = r[4] | 0, total = hv + av;
    centredText(FONT_SMALL, r[0] | "", cx, y, rowH, B_DIM, labelW);
    // Bars grow outwards from the label.
    int hx = cx - labelW / 2 - 4, ax = cx + labelW / 2 + 4, by = y + rowH / 2 - 3;
    // No track behind the bars (a grey one passed for a full bar); a tick
    // by the label marks where each starts.
    gfx->drawFastVLine(hx, by - 1, 8, B_LINE);
    gfx->drawFastVLine(ax - 1, by - 1, 8, B_LINE);
    // Each bar is that side's share of the total: 57/43 looks like 57/43.
    int hw = total ? barW * hv / total : 0, aw = total ? barW * av / total : 0;
    if (hw > 0) gfx->fillRoundRect(hx - max(hw, 6), by, max(hw, 6), 6, 3, hc);
    if (aw > 0) gfx->fillRoundRect(ax, by, max(aw, 6), 6, 3, ac);
    gfx->setFont(FONT_PILL_SM);
    String hs = r[1] | "", as = r[2] | "";
    drawTextCentredY(gfx, FONT_PILL_SM, hs, 6, y, rowH, hv >= av ? B_TEXT : B_DIM);
    drawTextCentredY(gfx, FONT_PILL_SM, as, SCREEN_WIDTH - 6 - textWidth(gfx, as), y, rowH, av >= hv ? B_TEXT : B_DIM);
  }
  if (goals) {
    auto joined = [](JsonArray a) {
      String s;
      for (JsonVariant g : a) { if (s.length()) s += ", "; s += g.as<const char *>(); }
      return s;
    };
    gfx->drawFastHLine(4, BOTTOM_ROW_Y - 16, SCREEN_WIDTH - 8, B_LINE);
    gfx->setFont(FONT_SMALL);
    String h = fitText(gfx, joined(hg), cx - 12), a = fitText(gfx, joined(ag), cx - 12);
    drawTextCentredY(gfx, FONT_SMALL, h, 6, BOTTOM_ROW_Y - 15, 14, B_TEXT);
    drawTextCentredY(gfx, FONT_SMALL, a, SCREEN_WIDTH - 6 - textWidth(gfx, a), BOTTOM_ROW_Y - 15, 14, B_TEXT);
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
  footballStats = false;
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

  String me = doc["table"]["team"] | "";
  uint16_t club = clubColour(doc["table"]["colour"] | "");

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
