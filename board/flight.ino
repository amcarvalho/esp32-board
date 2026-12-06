// flight.ino: Flight: one flight someone is following (picked on the
// board's page): its status, the route with the plane along it, departure
// and arrival times with any delay, a countdown, and height and speed in
// the air. The server sends text. Same palette as Sky tonight (sky.ino).
// Part of the board sketch; shared state is declared in board.ino.

uint16_t flightKindColour(const String &kind) {
  if (kind == "air")    return darkTheme ? gfx->color565(60, 150, 255) : gfx->color565(20, 110, 220);
  if (kind == "late")   return K_WARN;
  if (kind == "landed") return K_GOOD;
  if (kind == "bad")    return K_BAD;
  return darkTheme ? gfx->color565(95, 110, 135) : gfx->color565(120, 132, 150);
}

// A plane seen from above, pointing right, about 17 x 15 px centred on (cx, cy).
void drawPlane(int cx, int cy, uint16_t c) {
  gfx->fillRoundRect(cx - 8, cy - 1, 17, 3, 1, c);                      // fuselage
  gfx->fillTriangle(cx + 2, cy, cx - 3, cy - 7, cx - 1, cy, c);          // wings
  gfx->fillTriangle(cx + 2, cy, cx - 3, cy + 7, cx - 1, cy, c);
  gfx->fillTriangle(cx - 6, cy, cx - 9, cy - 4, cx - 8, cy, c);          // tail
  gfx->fillTriangle(cx - 6, cy, cx - 9, cy + 4, cx - 8, cy, c);
}

// "Departs" over "10:42  +12m": one end of the trip.
void drawFlightTime(int x, int y, JsonObject t, bool right) {
  String label = t["label"] | "";
  String time = t["time"] | "--:--";
  String late = t["late"] | "";
  gfx->setFont(FONT_SMALL);
  int lw = textWidth(gfx, label);
  drawTextCentredY(gfx, FONT_SMALL, label, right ? x - lw : x, y, 14, K_DIM);
  gfx->setFont(FONT_NOTE_M);
  int tw = textWidth(gfx, time);
  gfx->setFont(FONT_SMALL);
  int ew = late.length() ? textWidth(gfx, late) + 5 : 0;
  int x0 = right ? x - tw - ew : x;
  gfx->setFont(FONT_NOTE_M);
  drawTextCentredY(gfx, FONT_NOTE_M, time, x0, y + 14, 20, K_TEXT);
  if (late.length()) {
    gfx->setFont(FONT_SMALL);
    drawTextCentredY(gfx, FONT_SMALL, late, x0 + tw + 5, y + 18, 14, late[0] == '+' ? K_WARN : K_GOOD);
  }
}

void showFlight(JsonObject doc) {
  String key;
  for (const char *k : {"number", "airline", "status", "kind", "from", "to", "dep", "arr", "progress", "countdown",
                        "info", "note"}) {
    serializeJson(doc[k], key);
  }
  String title = doc["title"] | "Flight";
  if (title != weatherTitle) {
    weatherTitle = title;  // the bottom row: "Flight TP1336 · Update in 9s"
    lastSecondShown = -1;
  }
  if (key == flightKey) return;
  flightKey = key;

  skyPalette(false);
  gfx->fillRect(0, 0, SCREEN_WIDTH, BOTTOM_ROW_Y, K_BG);
  const int x = 4, w = SCREEN_WIDTH - 8, y = K_CARD_Y, x0 = x + 10, x1 = x + w - 10;
  gfx->fillRoundRect(x, y + 1, w, K_CARD_H, 9, K_SHADOW);
  gfx->fillRoundRect(x, y, w, K_CARD_H, 9, K_CARD);

  if (doc["status"].isNull()) {
    // Nothing to show yet (not found, or the service isn't answering).
    drawPlane(SCREEN_WIDTH / 2, y + 36, flightKindColour("air"));
    gfx->setFont(FONT_MED);
    std::vector<String> lines = wrapText(gfx, doc["note"] | "No flight to follow", w - 30);
    int ly = y + 56;
    for (size_t i = 0; i < lines.size() && i < 4; i++, ly += 18) {
      drawTextCentredY(gfx, FONT_MED, lines[i], (SCREEN_WIDTH - textWidth(gfx, lines[i])) / 2, ly, 18, K_DIM);
    }
    return;
  }

  // Top: the flight and airline, and the status in a coloured pill.
  String kind = doc["kind"] | "ok";
  uint16_t kc = flightKindColour(kind);
  String status = doc["status"] | "";
  gfx->setFont(FONT_PILL_SM);
  int sw = textWidth(gfx, status) + 14;
  gfx->fillRoundRect(x1 - sw, y + 6, sw, 17, 8, kc);
  drawTextCentredY(gfx, FONT_PILL_SM, status, x1 - sw + 7, y + 6, 17, WHITE);
  String number = doc["number"] | "";
  gfx->setFont(FONT_PILL);
  int nw = textWidth(gfx, number);
  drawTextCentredY(gfx, FONT_PILL, number, x0, y + 6, 17, K_TEXT);
  gfx->setFont(FONT_SMALL);
  String airline = fitText(gfx, doc["airline"] | "", x1 - sw - x0 - nw - 14);
  drawTextCentredY(gfx, FONT_SMALL, airline, x0 + nw + 7, y + 7, 16, K_DIM);

  // Middle: OPO ----✈---- LGW, with the cities under the codes.
  String from = doc["from"]["code"] | "?";
  String to = doc["to"]["code"] | "?";
  gfx->setFont(FONT_TEMP);
  int fw = textWidth(gfx, from), tw = textWidth(gfx, to);
  drawTextCentredY(gfx, FONT_TEMP, from, x0, y + 28, 30, K_TEXT);
  drawTextCentredY(gfx, FONT_TEMP, to, x1 - tw, y + 28, 30, K_TEXT);
  gfx->setFont(FONT_SMALL);
  String fc = fitText(gfx, doc["from"]["city"] | "", 120);
  String tc = fitText(gfx, doc["to"]["city"] | "", 120);
  drawTextCentredY(gfx, FONT_SMALL, fc, x0, y + 58, 14, K_DIM);
  drawTextCentredY(gfx, FONT_SMALL, tc, x1 - textWidth(gfx, tc), y + 58, 14, K_DIM);

  int lx0 = x0 + fw + 12, lx1 = x1 - tw - 12, ly = y + 43;
  int progress = doc["progress"] | 0;
  if (progress < 0) progress = 0;
  if (progress > 100) progress = 100;
  int px = lx0 + (lx1 - lx0) * progress / 100;
  for (int i = lx0; i < lx1; i += 6) gfx->drawFastHLine(i, ly, 3, K_LINE);   // still to fly: dashes
  if (px > lx0) gfx->fillRect(lx0, ly - 1, px - lx0, 3, kc);                 // flown: solid
  gfx->fillCircle(lx0, ly, 3, progress > 0 ? kc : K_LINE);
  gfx->fillCircle(lx1, ly, 3, progress >= 100 ? kc : K_LINE);
  int planeX = px < lx0 + 9 ? lx0 + 9 : (px > lx1 - 9 ? lx1 - 9 : px);
  gfx->fillRect(planeX - 10, ly - 8, 21, 17, K_CARD);
  drawPlane(planeX, ly, kind == "bad" ? K_DIM : K_TEXT);

  gfx->drawFastHLine(x0, y + 77, x1 - x0, K_LINE);

  // Bottom: departure and arrival times, then the countdown and height/speed.
  drawFlightTime(x0, y + 82, doc["dep"], false);
  drawFlightTime(x1, y + 82, doc["arr"], true);
  String countdown = doc["countdown"] | "";
  String info = doc["info"] | "";
  gfx->setFont(FONT_NOTE_S);
  countdown = fitText(gfx, countdown, 130);
  drawTextCentredY(gfx, FONT_NOTE_S, countdown, (SCREEN_WIDTH - textWidth(gfx, countdown)) / 2, y + 90, 18, kc);
  gfx->setFont(FONT_SMALL);
  info = fitText(gfx, info, w - 20);
  drawTextCentredY(gfx, FONT_SMALL, info, (SCREEN_WIDTH - textWidth(gfx, info)) / 2, y + 124, 16, K_DIM);
}
