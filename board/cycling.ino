// cycling.ino: Road cycling. The next race with a countdown and the ones
// after it ("next"), today's stage with its profile and the overall
// standings ("race"), or a race's top five ("result").
// Part of the board sketch; shared state is declared in board.ino.

// =====================================================================
//                              CYCLING
// =====================================================================
const int CY_HEAD_H = 24;
const int CY_SPLIT = 190;  // the divider before the right-hand list

// A road bike facing right, 34 x 19 px from (x, y).
void drawBike(int x, int y, uint16_t frame) {
  uint16_t tyre = darkTheme ? gfx->color565(150, 154, 164) : gfx->color565(60, 64, 72);
  const int rx = x + 6, fx = x + 27, wy = y + 12, bx = x + 14;  // wheels, bottom bracket
  for (int cx : {rx, fx}) {
    gfx->drawCircle(cx, wy, 6, tyre);
    gfx->fillCircle(cx, wy, 1, tyre);
  }
  for (int d = 0; d < 2; d++) {                              // 2 px thick
    gfx->drawLine(rx, wy - d, bx, wy - d, frame);            // chain stay
    gfx->drawLine(rx, wy - d, x + 12, y + 4 - d, frame);     // seat stay
    gfx->drawLine(bx + d, wy, x + 12 + d, y + 3, frame);     // seat tube
    gfx->drawLine(x + 12, y + 4 + d, x + 24, y + 3 + d, frame);  // top tube
    gfx->drawLine(bx, wy - d, x + 24, y + 4 - d, frame);     // down tube
    gfx->drawLine(fx - d, wy, x + 24 - d, y + 3, frame);     // fork
  }
  gfx->fillRect(x + 9, y + 1, 7, 2, tyre);                   // saddle
  gfx->drawLine(x + 24, y + 3, x + 24, y + 1, tyre);         // handlebar
  gfx->drawFastHLine(x + 24, y, 5, tyre);
  gfx->drawFastVLine(x + 29, y + 1, 3, tyre);
}

// A stage's profile, w x h px from (x, y): the skyline of its kind.
void drawProfile(const String &kind, int x, int y, int w, int h) {
  // Heights in % of h, evenly spaced along the width.
  static const uint8_t flat[] = {24, 30, 26, 34, 28, 25, 33, 27, 24, 31, 26};
  static const uint8_t hilly[] = {22, 40, 28, 58, 34, 50, 30, 68, 40, 60, 46};
  static const uint8_t mountain[] = {12, 22, 60, 28, 84, 36, 20, 70, 34, 62, 100};
  static const uint8_t trial[] = {28, 28, 34, 40, 38, 32, 30, 36, 44, 38, 32};
  const uint8_t *p = kind == "mountain" ? mountain : kind == "hilly" ? hilly : kind == "flat" ? flat : trial;
  uint16_t c = kind == "mountain" ? gfx->color565(215, 60, 50) : kind == "hilly" ? gfx->color565(240, 150, 30)
             : kind == "flat"     ? gfx->color565(60, 170, 80) : gfx->color565(60, 130, 230);
  for (int i = 0; i < w; i++) {
    int at = i * 10, k = min(9, at / w), part = at - k * w;
    int top = (p[k] * (w - part) + p[k + 1] * part) * h / (100 * w);
    gfx->drawFastVLine(x + i, y + h - top, top, c);
  }
  gfx->drawFastHLine(x, y + h, w, B_LINE);
}

void cyText(const uint8_t *font, const String &s, int x, int y, int h, uint16_t c, int maxW) {
  gfx->setFont(font);
  drawTextCentredY(gfx, font, fitText(gfx, s, maxW), x, y, h, c);
}

void cyRight(const uint8_t *font, const String &s, int x, int y, int h, uint16_t c) {
  gfx->setFont(font);
  drawTextCentredY(gfx, font, s, x - textWidth(gfx, s), y, h, c);
}

// On the right: the races coming up, the biggest in bold.
void drawRaceList(JsonArray races, const char *title) {
  const int x = CY_SPLIT + 10, w = SCREEN_WIDTH - 6 - x;
  cyText(FONT_SMALL, title, x, CY_HEAD_H + 4, 12, B_DIM, w);
  int y = CY_HEAD_H + 18;
  for (JsonObject r : races) {
    bool big = r["big"] | false;
    cyText(big ? FONT_PILL_SM : FONT_SMALL, r["name"] | "", x, y, 13, B_TEXT, w);
    cyText(FONT_SMALL, r["dates"] | "", x, y + 12, 12, B_DIM, w);
    y += 28;
  }
}

// On the right during a race: the overall standings.
void drawOverall(JsonArray rows, const String &title, uint16_t jersey) {
  const int x = CY_SPLIT + 8, right = SCREEN_WIDTH - 10;
  cyText(FONT_SMALL, title, x, CY_HEAD_H + 4, 12, B_DIM, right - x);
  int y = CY_HEAD_H + 20, i = 0;
  for (JsonObject r : rows) {
    String gap = i ? String(r["gap"] | "") : String("");  // the leader's is a total time
    gfx->setFont(FONT_SMALL);
    int gw = gap.length() ? textWidth(gfx, gap) + 4 : 0;
    if (i == 0) gfx->fillRect(x, y + 3, 3, 14, jersey);
    cyText(FONT_SMALL, String((int)(r["pos"] | 0)), x + 6, y, 20, B_DIM, 12);
    cyText(i ? FONT_SMALL : FONT_PILL_SM, r["name"] | "", x + 16, y, 20, B_TEXT, right - x - 16 - gw);
    if (gw) cyRight(FONT_SMALL, gap, right, y, 20, B_DIM);
    y += 22;
    i++;
  }
}

void drawNextRace(JsonObject doc) {
  JsonObject r = doc["race"];
  const int x = 10, w = CY_SPLIT - 18;
  cyText(FONT_SMALL, r["type"] | "", x, CY_HEAD_H + 4, 12, B_DIM, w);
  // The name as big as fits.
  String name = r["name"] | "";
  const uint8_t *font = FONT_BIG;
  for (const uint8_t *f : {(const uint8_t *)FONT_BIG, (const uint8_t *)FONT_ROW, (const uint8_t *)FONT_PILL}) {
    font = f;
    gfx->setFont(f);
    if (textWidth(gfx, name) <= w) break;
  }
  cyText(font, name, x, CY_HEAD_H + 17, 20, B_TEXT, w);
  String when = r["when"] | "";
  cyText(FONT_TEMP, when, x, CY_HEAD_H + 42, 30, when == "Today" ? COL_GOOD : B_DUE, w);
  cyText(FONT_ROW, r["dates"] | "", x, CY_HEAD_H + 76, 18, B_TEXT, w);
  String info = r["info"] | "", also = doc["also"] | "";
  if (!info.length()) { info = also; also = ""; }
  gfx->setFont(FONT_SMALL);
  std::vector<String> lines = wrapText(gfx, info, w);
  int y = CY_HEAD_H + 97;
  for (size_t i = 0; i < lines.size() && i < (also.length() ? 1 : 2); i++, y += 14)
    cyText(FONT_SMALL, lines[i], x, y, 14, B_DIM, w);
  if (also.length()) cyText(FONT_SMALL, also, x, y, 14, B_DIM, w);
}

void drawStage(JsonObject doc) {
  JsonObject s = doc["stage"];
  const int x = 10, right = CY_SPLIT - 8, w = right - x;
  String title = s["title"] | "", of = s["of"] | "", when = s["when"] | "";
  if (title != "Prologue") title += " of " + of;
  cyText(FONT_PILL, title, x, CY_HEAD_H + 4, 16, B_TEXT, w);
  cyRight(FONT_PILL_SM, when, right, CY_HEAD_H + 4, 16, when == "Today" ? COL_GOOD : B_DUE);

  drawProfile(s["kind"] | "", x, CY_HEAD_H + 23, w, 26);

  // Where from, where to (a time trial or a loop can have one place).
  String from = s["from"] | "", to = s["to"] | "";
  int y = CY_HEAD_H + 54;
  if (to.length() && to != from) {
    cyText(FONT_PILL, from, x, y, 16, B_TEXT, w);
    gfx->fillTriangle(x + 1, y + 20, x + 1, y + 28, x + 7, y + 24, B_DIM);
    cyText(FONT_PILL, to, x + 12, y + 16, 16, B_TEXT, w - 12);
  } else {
    cyText(FONT_BIG, from, x, y + 6, 20, B_TEXT, w);
  }
  String km = s["km"] | "", label = s["label"] | "";
  String info = km.length() ? km + " km" : String("");
  if (label.length()) info += (info.length() ? "  \xC2\xB7  " : "") + label;
  cyText(FONT_SMALL, info, x, y + 34, 13, B_DIM, w);

  // The bottom line: today's winner, else the last stage's; then another race.
  String winner = s["winner"] | "", last = doc["last"] | "", also = doc["also"] | "";
  bool rest = doc["rest"] | false;
  String line = winner.length() ? "Won by " + winner : rest ? "Rest day. " + last : last;
  if (!line.length() && !also.length()) return;  // the first morning
  gfx->drawFastHLine(x, y + 50, w, B_LINE);
  int at = also.length() ? y + 52 : y + 57;
  cyText(winner.length() ? FONT_PILL_SM : FONT_SMALL, line, x, at, 13, winner.length() ? B_DUE : B_TEXT, w);
  if (also.length()) cyText(FONT_SMALL, also, x, at + 12, 12, B_DIM, w);
}

void drawRaceResult(JsonObject doc) {
  const uint16_t podium[] = {gfx->color565(255, 200, 0), gfx->color565(200, 205, 215), gfx->color565(205, 127, 50)};
  const int right = CY_SPLIT - 8;
  int y = CY_HEAD_H + 4, i = 0;
  for (JsonObject r : doc["items"].as<JsonArray>()) {
    String gap = r["gap"] | "";
    gfx->setFont(FONT_SMALL);
    int gw = gap.length() ? textWidth(gfx, gap) + 6 : 0;
    cyText(FONT_ROW, String((int)(r["pos"] | 0)), 10, y, 22, i < 3 && darkTheme ? podium[i] : B_DIM, 16);
    String name = r["name"] | "";
    gfx->setFont(FONT_PILL);
    bool fits = textWidth(gfx, name) <= right - 26 - gw;
    cyText(fits ? FONT_PILL : FONT_PILL_SM, name, 26, y, 22, B_TEXT, right - 26 - gw);
    if (gw) cyRight(FONT_SMALL, gap, right, y, 22, B_DIM);
    y += 22;
    i++;
  }
  cyText(FONT_SMALL, doc["also"] | "", 10, BOTTOM_ROW_Y - 16, 13, B_DIM, right - 10);
}

void showCycling(JsonObject doc) {
  String key = jsonKey(doc, {"layout", "title", "items", "items_title", "race", "stage", "last", "rest", "upcoming", "also", "colour", "note"});
  if (key == cyclingKey) return;  // already on screen
  cyclingKey = key;

  gfx->fillRect(0, 0, SCREEN_WIDTH, BOTTOM_ROW_Y, B_BG);
  String layout = doc["layout"] | "next", note = doc["note"] | "", colour = doc["colour"] | "";
  uint16_t accent = hexColour(colour, gfx->color565(60, 150, 240));  // the leader's jersey, or blue
  gfx->fillRect(10, 7, 4, 12, accent);
  cyText(FONT_TITLE, doc["title"] | "Cycling", 20, 3, CY_HEAD_H - 6, B_TEXT, SCREEN_WIDTH - 20 - 52);
  gfx->drawFastHLine(10, CY_HEAD_H, SCREEN_WIDTH - 20, B_LINE);
  drawBike(SCREEN_WIDTH - 10 - 34, 3, accent);

  if (note.length()) {
    centredText(FONT_ROW, note, SCREEN_WIDTH / 2, 70, 24, B_TEXT, SCREEN_WIDTH - 20);
    return;
  }
  gfx->drawFastVLine(CY_SPLIT, CY_HEAD_H + 8, BOTTOM_ROW_Y - CY_HEAD_H - 14, B_LINE);
  JsonArray items = doc["items"].as<JsonArray>(), upcoming = doc["upcoming"].as<JsonArray>();
  if (layout == "race") {
    drawStage(doc);
    if (items.size()) drawOverall(items, doc["items_title"] | "Overall", accent);
    else drawRaceList(upcoming, "Coming up");
  } else if (layout == "result") {
    drawRaceResult(doc);
    drawRaceList(upcoming, "Coming up");
  } else {
    drawNextRace(doc);
    drawRaceList(items, "After that");
  }
}
