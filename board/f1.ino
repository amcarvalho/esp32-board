// f1.ino: Formula 1. The next race weekend (each session, a countdown to
// the next, "Live now" during one), or the last race's result, with the
// championship standings on the right. During a race ("live" from the
// server): the whole running order in two columns, with the lap.
// Part of the sketch; shared state is declared in board.ino.

// =====================================================================
//                                F1
// =====================================================================
const int F1_HEAD_H = 24;
const int F1_SPLIT = 206;  // the divider before the standings

uint16_t f1Red() { return gfx->color565(225, 6, 0); }

uint16_t hexColour(const char *hex) {
  if (!hex || strlen(hex) != 7 || hex[0] != '#') return B_DIM;
  long v = strtol(hex + 1, nullptr, 16);
  return gfx->color565((v >> 16) & 0xFF, (v >> 8) & 0xFF, v & 0xFF);
}

// A little open-wheel race car facing right, 40 x 17 px from (x, y).
void drawF1Car(int x, int y) {
  uint16_t red = f1Red();
  uint16_t tyre = darkTheme ? gfx->color565(70, 72, 80) : gfx->color565(40, 42, 48);
  uint16_t hub = gfx->color565(170, 172, 178);
  gfx->fillRect(x, y + 2, 8, 3, red);                                       // rear wing
  gfx->fillRect(x + 2, y + 5, 2, 4, red);
  gfx->fillTriangle(x + 6, y + 9, x + 22, y + 9, x + 11, y + 4, red);       // engine cover
  gfx->fillRect(x + 4, y + 9, 26, 4, red);                                  // floor and sidepods
  gfx->fillCircle(x + 17, y + 7, 2, B_TEXT);                                // driver's helmet
  gfx->fillTriangle(x + 29, y + 9, x + 29, y + 13, x + 39, y + 12, red);    // nose
  gfx->fillRect(x + 33, y + 13, 7, 2, red);                                 // front wing
  for (int cx : {x + 8, x + 28}) {
    gfx->fillCircle(cx, y + 12, 4, tyre);
    gfx->fillCircle(cx, y + 12, 1, hub);
  }
}

// A gold trophy, 26 x 30 px from (x, y): a cup with handles, a stem and a base.
void drawTrophy(int x, int y) {
  uint16_t gold = gfx->color565(255, 195, 30), shade = gfx->color565(215, 145, 10);
  uint16_t shine = gfx->color565(255, 240, 160), base = darkTheme ? gfx->color565(150, 95, 50) : gfx->color565(120, 70, 30);
  gfx->drawCircle(x + 4, y + 8, 4, gold);                         // handles
  gfx->drawCircle(x + 21, y + 8, 4, gold);
  gfx->fillRect(x + 5, y, 16, 10, gold);                          // the cup
  gfx->fillCircle(x + 13, y + 9, 8, gold);
  gfx->fillRect(x + 5, y, 16, 1, shade);
  gfx->drawFastVLine(x + 9, y + 2, 9, shine);                     // a shine
  gfx->fillRect(x + 11, y + 17, 4, 5, shade);                     // the stem
  gfx->fillRect(x + 7, y + 22, 12, 3, gold);
  gfx->fillRect(x + 4, y + 25, 18, 5, base);                      // the base
}

// Off-season: the champions of the season just finished.
void drawF1Champion(JsonObject c, const String &note) {
  uint16_t gold = darkTheme ? gfx->color565(255, 200, 0) : gfx->color565(200, 140, 0);
  const int x0 = 10, tx = 46, w = F1_SPLIT - 10 - tx;
  drawTrophy(x0 + 2, F1_HEAD_H + 10);
  String head = String((const char *)(c["season"] | "")) + " CHAMPION";
  drawTextCentredY(gfx, FONT_PILL_SM, head, tx, F1_HEAD_H + 6, 14, gold);
  // The full name if it fits, a size smaller if that fits, else the surname.
  String name = c["name"] | "";
  const uint8_t *font = FONT_BIG;
  gfx->setFont(font);
  if (textWidth(gfx, name) > w) {
    font = FONT_ROW;
    gfx->setFont(font);
    if (textWidth(gfx, name) > w && String((const char *)(c["surname"] | "")).length()) {
      name = c["surname"] | "";
      font = FONT_BIG;
      gfx->setFont(font);
    }
  }
  drawTextCentredY(gfx, font, fitText(gfx, name, w), tx, F1_HEAD_H + 20, 22, B_TEXT);
  String team = c["team"] | "", pts = String((const char *)(c["points"] | "")) + " pts";
  gfx->fillRect(tx, F1_HEAD_H + 46, 3, 11, hexColour(c["colour"] | ""));
  gfx->setFont(FONT_SMALL);
  String line = team.length() ? team + "  \xC2\xB7  " + pts : pts;
  drawTextCentredY(gfx, FONT_SMALL, fitText(gfx, line, w - 8), tx + 8, F1_HEAD_H + 44, 14, B_DIM);

  JsonObject t = c["teams"];
  int y = F1_HEAD_H + 68;
  gfx->drawFastHLine(x0, y, F1_SPLIT - 20, B_LINE);
  if (!t.isNull()) {
    drawTextCentredY(gfx, FONT_SMALL, "TEAMS' CHAMPION", x0, y + 5, 12, B_DIM);
    gfx->fillRect(x0, y + 22, 3, 12, hexColour(t["colour"] | ""));
    String tn = t["name"] | "", tp = String((const char *)(t["points"] | "")) + " pts";
    gfx->setFont(FONT_SMALL);
    int tpw = textWidth(gfx, tp);
    drawTextCentredY(gfx, FONT_SMALL, tp, F1_SPLIT - 10 - tpw, y + 20, 16, B_DIM);
    gfx->setFont(FONT_PILL);
    drawTextCentredY(gfx, FONT_PILL, fitText(gfx, tn, F1_SPLIT - 20 - tpw - 16), x0 + 8, y + 20, 16, B_TEXT);
  }
  if (note.length()) {
    gfx->setFont(FONT_SMALL);
    drawTextCentredY(gfx, FONT_SMALL, fitText(gfx, note, F1_SPLIT - 20), x0, BOTTOM_ROW_Y - 18, 14, B_DIM);
  }
}

void drawStandings(JsonArray rows, const String &title) {
  const int x = F1_SPLIT + 10, w = SCREEN_WIDTH - 8 - x;
  drawTextCentredY(gfx, FONT_SMALL, title, x, F1_HEAD_H + 4, 12, B_DIM);
  int y = F1_HEAD_H + 20;
  for (JsonObject r : rows) {
    String pos = r["pos"] | "", code = r["code"] | "", pts = r["points"] | "";
    drawTextCentredY(gfx, FONT_SMALL, pos, x, y, 20, B_DIM);
    gfx->fillRect(x + 12, y + 4, 3, 12, hexColour(r["colour"] | ""));
    drawTextCentredY(gfx, FONT_PILL, code, x + 20, y, 20, B_TEXT);
    gfx->setFont(FONT_SMALL);
    drawTextCentredY(gfx, FONT_SMALL, pts, x + w - textWidth(gfx, pts), y, 20, B_DIM);
    y += 22;
  }
}

void drawF1Weekend(JsonObject doc) {
  JsonObject next = doc["next"];
  String label = next["label"] | "";
  String when = next["when"] | "";
  bool live = when == "Live now";
  drawTextCentredY(gfx, FONT_ROW, label, 10, F1_HEAD_H + 4, 16, B_DIM);
  drawTextCentredY(gfx, FONT_TEMP, when, 10, F1_HEAD_H + 22, 26, live ? COL_GOOD : B_TEXT);

  // The weekend: day, session, UK time; done dimmed, the next one marked.
  int y = F1_HEAD_H + 56;
  for (JsonObject s : doc["items"].as<JsonArray>()) {
    String state = s["state"] | "";
    uint16_t done = darkTheme ? gfx->color565(150, 150, 150) : gfx->color565(130, 135, 145);
    uint16_t c = state == "done" ? done : state == "live" ? COL_GOOD : state == "next" ? B_DUE : B_TEXT;
    const uint8_t *font = (state == "next" || state == "live") ? FONT_PILL_SM : FONT_SMALL;
    if (state == "next" || state == "live")
      gfx->fillTriangle(10, y + 3, 10, y + 11, 14, y + 7, c);
    drawTextCentredY(gfx, font, s["day"] | "", 20, y, 14, c);
    drawTextCentredY(gfx, font, s["label"] | "", 52, y, 14, c);
    gfx->setFont(font);
    String t = s["time"] | "";
    drawTextCentredY(gfx, font, t, F1_SPLIT - 12 - textWidth(gfx, t), y, 14, c);
    y += 15;
  }
}

void drawF1Result(JsonArray rows) {
  const uint16_t podium[] = {gfx->color565(255, 200, 0), gfx->color565(200, 205, 215), gfx->color565(205, 127, 50)};
  int y = F1_HEAD_H + 6;
  int i = 0;
  for (JsonObject r : rows) {
    String pos = r["pos"] | "", code = r["code"] | "", team = r["team"] | "", gap = r["gap"] | "";
    uint16_t pc = i < 3 && darkTheme ? podium[i] : B_DIM;
    drawTextCentredY(gfx, FONT_ROW, pos, 10, y, 24, pc);
    gfx->fillRect(30, y + 5, 3, 14, hexColour(r["colour"] | ""));
    drawTextCentredY(gfx, FONT_ROW, code, 38, y, 24, B_TEXT);
    gfx->setFont(FONT_SMALL);
    String g = fitText(gfx, gap, 70);
    drawTextCentredY(gfx, FONT_SMALL, g, F1_SPLIT - 10 - textWidth(gfx, g), y, 24, B_TEXT);
    String tm = fitText(gfx, team, F1_SPLIT - 10 - textWidth(gfx, g) - 86);
    drawTextCentredY(gfx, FONT_SMALL, tm, 80, y, 24, B_DIM);
    y += 24;
    i++;
  }
}

// The running order: 1-10 on the left, 11-20 on the right.
void drawF1Live(JsonArray rows) {
  const uint16_t podium[] = {gfx->color565(255, 200, 0), gfx->color565(200, 205, 215), gfx->color565(205, 127, 50)};
  const int colW = SCREEN_WIDTH / 2, top = F1_HEAD_H + 3;
  int n = rows.size(), perCol = (n + 1) / 2;
  if (perCol == 0) return;
  int rowH = min(16, (BOTTOM_ROW_Y - top - 1) / perCol);
  gfx->drawFastVLine(colW, top + 2, BOTTOM_ROW_Y - top - 5, B_LINE);
  for (int i = 0; i < n; i++) {
    JsonObject r = rows[i];
    int x = i < perCol ? 0 : colW, y = top + (i % perCol) * rowH;
    String pos = String((int)(r["pos"] | 0)), code = r["code"] | "", name = r["name"] | "";
    gfx->setFont(FONT_PILL_SM);
    drawTextCentredY(gfx, FONT_PILL_SM, pos, x + 20 - textWidth(gfx, pos), y, rowH,
                     i < 3 && darkTheme ? podium[i] : B_DIM);
    gfx->fillRect(x + 24, y + 2, 3, rowH - 4, hexColour(r["colour"] | ""));
    drawTextCentredY(gfx, FONT_PILL_SM, code, x + 31, y, rowH, B_TEXT);
    gfx->setFont(FONT_SMALL);
    name = fitText(gfx, name, colW - 66 - 4);
    drawTextCentredY(gfx, FONT_SMALL, name, x + 64, y, rowH, B_DIM);
  }
}

void showF1(JsonObject doc) {
  String key;
  serializeJson(doc["live"], key);
  serializeJson(doc["items"], key);
  serializeJson(doc["next"], key);
  serializeJson(doc["standings"], key);
  serializeJson(doc["champion"], key);
  key += String(doc["title"] | "") + String(doc["note"] | "");
  if (key == f1Key) return;  // already on screen
  f1Key = key;

  gfx->fillRect(0, 0, SCREEN_WIDTH, BOTTOM_ROW_Y, B_BG);
  JsonObject live = doc["live"];
  String title = live.isNull() ? String(doc["title"] | "Formula 1") : String(live["title"] | "Formula 1");
  gfx->setFont(FONT_TITLE);
  title = fitText(gfx, title, SCREEN_WIDTH - 20 - 48);
  gfx->fillRect(10, 7, 4, 12, f1Red());
  drawTextCentredY(gfx, FONT_TITLE, title, 20, 3, F1_HEAD_H - 6, B_TEXT);
  gfx->drawFastHLine(10, F1_HEAD_H, SCREEN_WIDTH - 20, B_LINE);
  drawF1Car(SCREEN_WIDTH - 10 - 40, 4);

  if (!live.isNull()) {
    drawF1Live(live["rows"].as<JsonArray>());
    return;
  }
  String note = doc["note"] | "";
  JsonArray items = doc["items"].as<JsonArray>();
  if (items.size() == 0 && !doc["champion"].isNull()) {
    drawF1Champion(doc["champion"].as<JsonObject>(), note);
  } else if (items.size() == 0) {
    drawTextCentredY(gfx, FONT_ROW, note.length() ? note : String("No races"), 10, 60, 30, B_TEXT);
  } else if (String(doc["layout"] | "") == "result") {
    drawF1Result(items);
  } else {
    drawF1Weekend(doc);
  }
  gfx->drawFastVLine(F1_SPLIT, F1_HEAD_H + 8, BOTTOM_ROW_Y - F1_HEAD_H - 14, B_LINE);
  drawStandings(doc["standings"].as<JsonArray>(), doc["standings_title"] | "Drivers");
}
