// train.ino: Train display (black, amber like a station's dot-matrix
// signs). Two layouts from the server:
//   "board":    the station's next departures: time, destination,
//               platform and expected time.
//   "platform": one platform's indicator: the next train, a scrolling
//               "Calling at" line, the two trains after it and a clock.
// Part of the board sketch; shared state is declared in board.ino.

// =====================================================================
//                               TRAIN
// =====================================================================
const int TR_HEAD_H = 20;              // board: station name and column titles
const int TR_ROW_H = 27;               // board: 5 rows below the header
const int TR_PLAT_X = 212, TR_PLAT_W = 28;
const int TR_RIGHT = SCREEN_WIDTH - 4;
const int TP_FIRST_H = 32;             // platform: first train
const int TP_ROW_Y = CALL_Y + CALL_H + 4, TP_ROW_H = 24;
const int TP_INFO_Y = TP_ROW_Y + 2 * TP_ROW_H + 2, TP_INFO_H = 14;
const int TP_CLOCK_Y = TP_INFO_Y + TP_INFO_H, TP_CLOCK_H = BOTTOM_ROW_Y - TP_CLOCK_Y;

uint16_t trainDim() { return B_DIM; }

uint16_t trainStateColour(const String &state) {
  if (state == "cancelled") return B_CANCEL;
  if (state == "late") return B_LATE;
  return B_TEXT;
}

void showTrains(JsonArray items, const String &layout, const String &title,
                const String &platform, const String &note) {
  trainPlatformLayout = layout == "platform";
  trainTitle = title;
  trainPlatform = platform;
  gfx->fillRect(0, 0, SCREEN_WIDTH, BOTTOM_ROW_Y, B_BG);
  if (trainPlatformLayout) drawPlatformBoard(items, note);
  else drawDepartureBoard(items, note);
  showScreen();
}

// Centred lines of text (the note when there are no trains).
void drawTrainNote(const String &text, int top, int height) {
  gfx->setFont(FONT_ROW);
  gfx->setTextSize(1);
  std::vector<String> rows = wrapText(gfx, text, SCREEN_WIDTH - 24);
  int n = min(3, (int)rows.size());
  const int lineH = 20;
  int y = top + (height - n * lineH) / 2;
  for (int i = 0; i < n; i++) {
    drawTextCentredY(gfx, FONT_ROW, rows[i], (SCREEN_WIDTH - textWidth(gfx, rows[i])) / 2, y, lineH, B_TEXT);
    y += lineH;
  }
}

// One train: [ordinal] time  destination  [platform]  status. The
// ordinal and status use sideFont (smaller for the first train, so its
// destination gets the room).
void drawTrainRow(JsonObject t, int y, int h, const uint8_t *font, const uint8_t *sideFont,
                  const String &ordinal, bool withPlatform) {
  String state = t["state"] | "ok";
  String status = t["status"] | "";
  int x = 4;
  if (ordinal.length()) {
    drawTextCentredY(gfx, sideFont, ordinal, x, y, h, B_TEXT);
    x += textWidth(gfx, "2nd") + 6;  // the widest ordinal
  }
  drawTextCentredY(gfx, font, t["time"] | "", x, y, h, B_TEXT);
  x += textWidth(gfx, "00:00") + 8;

  gfx->setFont(sideFont);
  int statusW = textWidth(gfx, status);
  int statusCol = max(statusW, textWidth(gfx, "Exp 00:00"));
  drawTextCentredY(gfx, sideFont, status, TR_RIGHT - statusW, y, h, trainStateColour(state));
  int destRight = TR_RIGHT - statusCol - 8;
  gfx->setFont(font);
  if (withPlatform) {
    String plat = t["plat"] | "";
    int pw = textWidth(gfx, plat);
    drawTextCentredY(gfx, font, plat, TR_PLAT_X + (TR_PLAT_W - pw) / 2, y, h, B_TEXT);
    destRight = TR_PLAT_X - 4;
  }
  gfx->setFont(font);
  String dest = fitText(gfx, t["dest"] | "", destRight - x);
  drawTextCentredY(gfx, font, dest, x, y, h, state == "cancelled" ? trainDim() : B_TEXT);
}

void drawDepartureBoard(JsonArray items, const String &note) {
  uint16_t dim = trainDim();
  gfx->setFont(FONT_PILL);
  String title = fitText(gfx, trainTitle, TR_PLAT_X - 12);
  drawTextCentredY(gfx, FONT_PILL, title, 4, 0, TR_HEAD_H, B_TEXT);
  gfx->setFont(FONT_SMALL);
  drawTextCentredY(gfx, FONT_SMALL, "Plat", TR_PLAT_X + (TR_PLAT_W - textWidth(gfx, "Plat")) / 2, 0, TR_HEAD_H, dim);
  drawTextCentredY(gfx, FONT_SMALL, "Expected", TR_RIGHT - textWidth(gfx, "Expected"), 0, TR_HEAD_H, dim);
  gfx->drawFastHLine(0, TR_HEAD_H - 1, SCREEN_WIDTH, dim);

  int count = min(MAX_TRAINS, (int)items.size());
  if (count == 0) {
    drawTrainNote(note.length() ? note : String("No departures in the next two hours"), TR_HEAD_H, BOTTOM_ROW_Y - TR_HEAD_H);
    return;
  }
  for (int i = 0; i < count; i++) {
    drawTrainRow(items[i], TR_HEAD_H + i * TR_ROW_H, TR_ROW_H, FONT_ROW, FONT_ROW, "", true);
  }
}

void drawPlatformBoard(JsonArray items, const String &note) {
  int count = min(3, (int)items.size());
  String calling = count ? String(items[0]["calling"] | "") : String("");
  if (calling != callingText) {
    callingText = calling;
    callingOffset = 0;
    callingCanvas->setFont(FONT_ROW);
    callingWidth = textWidth(callingCanvas, callingText);
  }

  if (count == 0) {
    callingCanvas->fillScreen(B_BG);
    drawTrainNote(note.length() ? note : "No trains from platform " + trainPlatform + " in the next two hours",
                  0, TP_INFO_Y);
  } else {
    drawTrainRow(items[0], 0, TP_FIRST_H, FONT_BIG, FONT_ROW, "1st", false);
    drawCalling(false);
    const char *ordinals[] = {"1st", "2nd", "3rd"};
    for (int i = 1; i < count; i++) {
      drawTrainRow(items[i], TP_ROW_Y + (i - 1) * TP_ROW_H, TP_ROW_H, FONT_ROW, FONT_ROW, ordinals[i], false);
    }
  }

  String info = trainTitle + "  \xC2\xB7  Platform " + trainPlatform;  // "Clapham Junction · Platform 3"
  gfx->setFont(FONT_SMALL);
  info = fitText(gfx, info, SCREEN_WIDTH - 10);
  drawTextCentredY(gfx, FONT_SMALL, info, (SCREEN_WIDTH - textWidth(gfx, info)) / 2, TP_INFO_Y, TP_INFO_H, trainDim());
  drawTrainClock();
}

// The scrolling "Calling at ..." line under the first train.
void drawCalling(bool advance) {
  Arduino_Canvas *c = callingCanvas;
  bool scrolls = callingWidth > CALL_W;
  if (advance && !scrolls) return;
  c->fillScreen(B_BG);
  c->setFont(FONT_ROW);
  c->setTextSize(1);
  c->setTextWrap(false);
  // Lighter and yellower than the amber around it, so it reads as its own line.
  c->setTextColor(darkTheme ? c->color565(255, 210, 90) : B_TEXT);
  const int baseline = 13;  // FONT_ROW cap height plus a pixel; descenders below
  if (scrolls) {
    if (advance) callingOffset = (callingOffset + 1) % (callingWidth + CALL_GAP);
    int x = -callingOffset;
    c->setCursor(x, baseline);
    c->print(callingText);
    c->setCursor(x + callingWidth + CALL_GAP, baseline);
    c->print(callingText);
  } else {
    c->setCursor(0, baseline);
    c->print(callingText);
  }
  flushSub(c, CALL_X, CALL_Y, CALL_W, CALL_H);
}

// Platform layout: a big clock like the one on station indicators.
// Called every second from drawBottomRow(), which shows the screen.
void drawTrainClock() {
  if (currentMode != MODE_TRAIN || !trainPlatformLayout) return;
  gfx->fillRect(0, TP_CLOCK_Y, SCREEN_WIDTH, TP_CLOCK_H, B_BG);
  time_t now = time(nullptr);
  struct tm t;
  localtime_r(&now, &t);
  char buf[9];
  snprintf(buf, sizeof(buf), "%02d:%02d:%02d", t.tm_hour, t.tm_min, t.tm_sec);
  gfx->setFont(FONT_HUGE);
  drawTextCentredY(gfx, FONT_HUGE, buf, (SCREEN_WIDTH - textWidth(gfx, buf)) / 2, TP_CLOCK_Y, TP_CLOCK_H, B_TEXT);
}
