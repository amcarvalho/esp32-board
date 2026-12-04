// bus.ino: Bus display (black): route, destination and minutes, sliding in when
// the list changes.
// Part of the board sketch; shared state is declared in board.ino.

// =====================================================================
//                               BUS
// =====================================================================
const int BUS_TOP = 4;
const int BUS_ROW_H = 30;

void showBuses(JsonArray items, bool forceAnimate) {
  int count = min(MAX_BUSES, (int)items.size());
  BusRow current[MAX_BUSES];
  for (int i = 0; i < count; i++) {
    JsonObject b = items[i];
    current[i].route = b["route"].as<String>();
    current[i].dest  = b["destination"].as<String>();
    current[i].due   = b["due_in_minutes"] | 0;
  }

  // Animate only when routes/destinations change, not just minutes.
  bool hasChanges = forceAnimate || count != previousBusCount;
  for (int i = 0; i < count && !hasChanges; i++) {
    if (current[i].route != previousBuses[i].route ||
        current[i].dest  != previousBuses[i].dest) {
      hasChanges = true;
    }
  }

  previousBusCount = count;
  for (int i = 0; i < count; i++) previousBuses[i] = current[i];

  gfx->fillRect(0, 0, SCREEN_WIDTH, BOTTOM_ROW_Y, B_BG);
  if (count == 0) {
    showMessage("No buses due", B_TEXT);
    return;
  }

  int y = BUS_TOP;
  for (int i = 0; i < count; i++) {
    if (hasChanges) {
      for (int xOffset = -40; xOffset <= 0; xOffset += 8) {
        gfx->fillRect(0, y, SCREEN_WIDTH, BUS_ROW_H - 2, B_BG);
        drawBusRow(current[i], y, xOffset);
        showScreen();
        delay(4);
      }
    } else {
      drawBusRow(current[i], y, 0);
    }

    if (i < count - 1) {
      gfx->drawFastHLine(0, y + BUS_ROW_H - 1, SCREEN_WIDTH, B_LINE);
    }
    y += BUS_ROW_H;
  }
}

void drawBusRow(const BusRow &row, int y, int xOffset) {
  const int h = BUS_ROW_H - 2;

  drawTextCentredY(gfx, FONT_BIG, row.route, 6 + xOffset, y, h, B_ROUTE);

  String dueText = (row.due == 0) ? "Due" : String(row.due) + " min";
  gfx->setFont(FONT_BIG);
  int dueW = textWidth(gfx, dueText);
  int dueX = SCREEN_WIDTH - 8 - dueW;
  drawTextCentredY(gfx, FONT_BIG, dueText, dueX + xOffset, y, h, B_DUE);

  const int destX = 62;
  gfx->setFont(FONT_ROW);
  String dest = fitText(gfx, row.dest, dueX - 10 - destX);
  drawTextCentredY(gfx, FONT_ROW, dest, destX + xOffset, y, h, B_TEXT);
}
