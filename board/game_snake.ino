// game_snake.ino: Snake. The snake keeps moving; each press turns it right
// (a quarter turn clockwise). Eat the dots to grow, don't hit the walls or
// yourself. It speeds up as it grows. The score is the dots eaten. Only
// the cells that change are drawn.

const int SN_CELL = 10, SN_COLS = 31, SN_ROWS = 14;
const int SN_X0 = 5, SN_Y0 = GAME_HEAD_H + 3;
const int SN_MAX = SN_COLS * SN_ROWS;
uint8_t snX[SN_MAX], snY[SN_MAX];          // a ring: the head at snHead
int snHead = 0, snLen = 0, snDir = 0;      // dir: 0 right, 1 down, 2 left, 3 up
int snTurns = 0;                           // presses waiting (applied one a step)
int snFoodX = 0, snFoodY = 0, snEaten = 0;
unsigned long snStepAt = 0;

uint16_t snBody() { return darkTheme ? gfx->color565(80, 210, 110) : gfx->color565(30, 150, 70); }
uint16_t snFood() { return gfx->color565(240, 60, 60); }

void snCell(int cx, int cy, uint16_t c, bool round) {
  int x = SN_X0 + cx * SN_CELL, y = SN_Y0 + cy * SN_CELL;
  gfx->fillRect(x, y, SN_CELL, SN_CELL, B_BG);
  if (round) gfx->fillCircle(x + SN_CELL / 2, y + SN_CELL / 2, SN_CELL / 2 - 1, c);
  else if (c != B_BG) gfx->fillRoundRect(x + 1, y + 1, SN_CELL - 2, SN_CELL - 2, 2, c);
}

void snFlushCell(int cy) { gameFlushRows(SN_Y0 + cy * SN_CELL, SN_CELL); }

bool snOnSnake(int x, int y, bool skipTail) {
  for (int i = 0; i < snLen - (skipTail ? 1 : 0); i++) {
    int k = (snHead - i + SN_MAX) % SN_MAX;
    if (snX[k] == x && snY[k] == y) return true;
  }
  return false;
}

void snPlaceFood() {
  do {
    snFoodX = esp_random() % SN_COLS;
    snFoodY = esp_random() % SN_ROWS;
  } while (snOnSnake(snFoodX, snFoodY, false));
  snCell(snFoodX, snFoodY, snFood(), true);
  snFlushCell(snFoodY);
}

void snakeStart() {
  gfx->fillScreen(B_BG);
  gameHeader("Snake");
  gameHeaderRight("0");
  gfx->drawRect(SN_X0 - 2, SN_Y0 - 2, SN_COLS * SN_CELL + 4, SN_ROWS * SN_CELL + 4, B_LINE);
  snLen = 4;
  snHead = 3;
  snDir = 0;
  snTurns = 0;
  snEaten = 0;
  for (int i = 0; i < snLen; i++) {
    snX[i] = 4 + i;
    snY[i] = SN_ROWS / 2;
    snCell(snX[i], snY[i], snBody(), false);
  }
  showScreen();
  snPlaceFood();
  snStepAt = millis() + 600;
}

String snWord(int n) {
  if (n >= 60) return "Serpent supreme";
  if (n >= 30) return "Long and slippery";
  if (n >= 15) return "Growing nicely";
  if (n >= 5) return "Peckish";
  return "Hungry still";
}

void snakeTick(unsigned long now) {
  if ((long)(now - snStepAt) < 0) return;
  snStepAt = now + max(70, 170 - snEaten * 3);
  if (snTurns > 0) { snDir = (snDir + 1) % 4; snTurns--; }
  int hx = snX[snHead] + (snDir == 0) - (snDir == 2), hy = snY[snHead] + (snDir == 1) - (snDir == 3);
  bool eat = hx == snFoodX && hy == snFoodY;
  if (hx < 0 || hy < 0 || hx >= SN_COLS || hy >= SN_ROWS || snOnSnake(hx, hy, !eat)) {
    // Crashed: the head in red, a moment, then the score.
    for (int i = 0; i < snLen; i++) {
      int k = (snHead - i + SN_MAX) % SN_MAX;
      snCell(snX[k], snY[k], gfx->color565(230, 50, 50), false);
    }
    showScreen();
    gameLed(255, 0, 0);
    delay(900);
    gameOver(snEaten, String(snEaten), snWord(snEaten));
    return;
  }
  if (!eat) {  // the tail moves on
    int tail = (snHead - snLen + 1 + SN_MAX) % SN_MAX;
    snCell(snX[tail], snY[tail], B_BG, false);
    snFlushCell(snY[tail]);
  } else {
    snLen++;
  }
  snHead = (snHead + 1) % SN_MAX;
  snX[snHead] = hx;
  snY[snHead] = hy;
  snCell(hx, hy, snBody(), false);
  snFlushCell(hy);
  if (eat) {
    snEaten++;
    gameHeaderRight(String(snEaten));
    gameFlushRows(0, GAME_HEAD_H);
    if (snLen >= SN_MAX) { gameOver(snEaten, String(snEaten), "The whole board!"); return; }
    snPlaceFood();
  }
}

void snakePress(unsigned long pressUs) {
  if (snTurns < 2) snTurns++;
}
