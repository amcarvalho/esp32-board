// game_darts.ino: Darts, 301. A line sweeps across the board: press to fix
// it, then a second line sweeps up and down: press again to throw where
// they cross (a dart lands within a few pixels of it). Three darts a turn
// count down from 301; going below zero is a bust (the turn doesn't
// count). Reach exactly zero to finish. The score is the darts thrown
// (fewer is better).

const int DA_CX = 92, DA_CY = GAME_HEAD_H + 1 + 72, DA_R = 60;
const int DA_ORDER[20] = {20, 1, 18, 4, 13, 6, 10, 15, 2, 17, 3, 19, 7, 16, 8, 11, 14, 9, 12, 5};
const int DA_START = 301, DA_MAX_DARTS = 99;
enum DartStage { DA_X, DA_Y, DA_SHOW };
DartStage daStage = DA_X;
int daLeft = 0, daTurnStart = 0, daThrown = 0, daInTurn = 0;
float daPhase = 0, daAimX = 0;
int daMarkX[3], daMarkY[3];
String daTurn[3];
String daLast;
unsigned long daFrameUs = 0, daAt = 0;

// The score where a dart lands (dx, dy from the centre): {points, multiplier, number}.
void daScore(float dx, float dy, int &points, int &mult, int &num) {
  float d = sqrt(dx * dx + dy * dy) / DA_R;
  points = mult = num = 0;
  if (d > 1) return;
  if (d < 0.037) { points = 50; mult = 2; num = 25; return; }
  if (d < 0.094) { points = 25; mult = 1; num = 25; return; }
  float a = atan2(dx, -dy) * 180 / PI;  // degrees clockwise from the top
  int seg = ((int)floor((a + 9 + 360) / 18)) % 20;
  num = DA_ORDER[seg];
  mult = (d >= 0.953) ? 2 : (d >= 0.582 && d < 0.629) ? 3 : 1;
  points = num * mult;
}

// The board's colour at a pixel (for drawing it and for wiping the lines).
uint16_t daPixel(int x, int y) {
  float dx = x - DA_CX, dy = y - DA_CY;
  float d = sqrt(dx * dx + dy * dy) / DA_R;
  if (d > 1) return B_BG;
  uint16_t red = gfx->color565(210, 40, 40), green = gfx->color565(20, 140, 70);
  if (d < 0.037) return red;
  if (d < 0.094) return green;
  float a = atan2(dx, -dy) * 180 / PI;
  int seg = ((int)floor((a + 9 + 360) / 18)) % 20;
  bool dark = seg % 2 == 0;
  if (d >= 0.953 || (d >= 0.582 && d < 0.629)) return dark ? red : green;
  return dark ? gfx->color565(25, 25, 25) : gfx->color565(240, 225, 190);
}

void daDrawBoard() {
  for (int y = DA_CY - DA_R; y <= DA_CY + DA_R; y++)
    for (int x = DA_CX - DA_R; x <= DA_CX + DA_R; x++) gfx->drawPixel(x, y, daPixel(x, y));
  gfx->setFont(FONT_SMALL);
  for (int i = 0; i < 20; i++) {  // the numbers round it
    float a = i * 18 * PI / 180;
    String n = String(DA_ORDER[i]);
    int nx = DA_CX + sin(a) * (DA_R + 8), ny = DA_CY - cos(a) * (DA_R + 8);
    drawTextCentredY(gfx, FONT_SMALL, n, nx - textWidth(gfx, n) / 2, ny - 4, 8, B_DIM);
  }
}

void daMarks() {
  for (int i = 0; i < daInTurn; i++) {
    gfx->fillCircle(daMarkX[i], daMarkY[i], 2, WHITE);
    gfx->drawCircle(daMarkX[i], daMarkY[i], 3, BLACK);
  }
}

// The line across (x fixed: vertical) or up and down (horizontal), inside the board.
void daLine(bool vertical, int at, bool wipe) {
  int off = vertical ? at - DA_CX : at - DA_CY;
  if (abs(off) >= DA_R) return;
  int half = (int)sqrt((float)(DA_R * DA_R - off * off));
  for (int i = -half; i <= half; i++) {
    int x = vertical ? at : DA_CX + i, y = vertical ? DA_CY + i : at;
    gfx->drawPixel(x, y, wipe ? daPixel(x, y) : gameAccent());
  }
}

void daPanel() {
  const int x = 178;
  gfx->fillRect(x, GAME_HEAD_H + 1, SCREEN_WIDTH - x, 170 - GAME_HEAD_H - 1, B_BG);
  drawTextCentredY(gfx, FONT_PILL_SM, "LEFT", x, GAME_HEAD_H + 8, 10, B_DIM);
  gfx->setFont(FONT_COUNT);
  gfx->setTextColor(B_TEXT);
  gfx->setCursor(x, GAME_HEAD_H + 22 + 42);
  gfx->print(String(daLeft));
  for (int i = 0; i < 3; i++) {
    String s = i < daInTurn ? daTurn[i] : "-";
    drawTextCentredY(gfx, FONT_PILL, s, x + i * 42, GAME_HEAD_H + 76, 14, i < daInTurn ? B_TEXT : B_DIM);
  }
  if (daLast.length()) drawTextCentredY(gfx, FONT_PILL, daLast, x, GAME_HEAD_H + 100, 14, gameGold());
  drawTextCentredY(gfx, FONT_SMALL, daStage == DA_Y ? "Press to throw" : "Press to fix the line", x, 154, 10, B_DIM);
}

void dartsStart() {
  daLeft = daTurnStart = DA_START;
  daThrown = daInTurn = 0;
  daLast = "";
  daStage = DA_X;
  gfx->fillScreen(B_BG);
  gameHeader("Darts");
  gameHeaderRight("0 darts");
  daDrawBoard();
  daPanel();
  showScreen();
  daFrameUs = micros();
}

int daSweep() { return (int)(DA_R * 0.98 * sin(daPhase)); }

void dartsTick(unsigned long now) {
  unsigned long us = micros();
  if (us - daFrameUs < 20000) return;
  float dt = min(0.05f, (us - daFrameUs) / 1e6f);
  daFrameUs = us;
  if (daStage == DA_SHOW) {
    if ((long)(now - daAt) < 0) return;
    if (daInTurn >= 3 || daLast.startsWith("Bust")) {  // the turn's over: clear the board
      daInTurn = 0;
      daTurnStart = daLeft;
      daDrawBoard();
    }
    daLast = "";
    daStage = DA_X;
    daPanel();
    showScreen();
    return;
  }
  if (now - gamePressAt > 30000) { endGame(false); return; }
  bool vertical = daStage == DA_X;
  int before = vertical ? DA_CX + daSweep() : DA_CY + daSweep();
  daPhase += 2.4 * dt;
  int after = vertical ? DA_CX + daSweep() : DA_CY + daSweep();
  daLine(vertical, before, true);
  if (!vertical) daLine(true, (int)daAimX, false);  // the fixed one stays
  daMarks();
  daLine(vertical, after, false);
  gameFlushRows(DA_CY - DA_R, 2 * DA_R + 1);
}

String daName(int points, int mult, int num) {
  if (!points) return "Miss";
  if (num == 25) return mult == 2 ? "Bull" : "25";
  return String(mult == 3 ? "T" : mult == 2 ? "D" : "") + String(num);
}

void dartsPress(unsigned long pressUs) {
  if (daStage == DA_X) {
    daAimX = DA_CX + daSweep();
    daStage = DA_Y;
    daPhase = (esp_random() % 628) / 100.0;
    daPanel();
    showScreen();
    return;
  }
  if (daStage != DA_Y) return;
  // Throw: where the lines cross, give or take a few pixels.
  int ax = (int)daAimX, ay = DA_CY + daSweep();
  daLine(true, ax, true);
  daLine(false, ay, true);
  int hx = ax + (int)(esp_random() % 7) - 3, hy = ay + (int)(esp_random() % 7) - 3;
  int points, mult, num;
  daScore(hx - DA_CX, hy - DA_CY, points, mult, num);
  daThrown++;
  daMarkX[daInTurn] = hx;
  daMarkY[daInTurn] = hy;
  daTurn[daInTurn] = daName(points, mult, num);
  daInTurn++;
  if (daLeft - points < 0) {
    daLeft = daTurnStart;
    daLast = "Bust! " + String(daTurnStart) + " left";
    gameLed(255, 60, 0);
  } else {
    daLeft -= points;
    daLast = points >= 50 ? "Bullseye!" : mult == 3 ? "Treble " + String(num) + "!" : points ? String(points) + " scored" : "Missed the board";
    gameLed(points >= 40 ? 0 : 0, points >= 40 ? 255 : 0, 0);
  }
  gameHeaderRight(String(daThrown) + (daThrown == 1 ? " dart" : " darts"));
  daMarks();
  daStage = DA_SHOW;
  daAt = millis() + 900;
  daPanel();
  showScreen();
  if (daLeft == 0) {
    delay(900);
    gameLed(0, 0, 0);
    gameOver(daThrown, String(daThrown), "darts  \xC2\xB7  Game shot!");
  } else if (daThrown >= DA_MAX_DARTS) {
    delay(900);
    gameOver(DA_MAX_DARTS, String(DA_MAX_DARTS), "darts  \xC2\xB7  Out of darts");
  }
}
