// game_flutter.ino: Flutter. A little bird drops unless you tap BOOT to
// flap; fly it through the gaps between the columns scrolling by. The
// score is the number of gaps flown through. The play area (everything
// under the header) is redrawn every frame.

const int FL_TOP = GAME_HEAD_H + 1;        // the sky starts here
const int FL_GROUND = 162;                 // and the ground here
const int FL_X = 70, FL_R = 7;             // the bird
const int FL_COL_W = 30;
const int FL_MAX = 4;                      // columns on screen at once
const float FL_FLAP = -230, FL_GRAVITY = 780;  // px/s, px/s²: a flap lifts about 34 px
float flY = 0, flVy = 0;
float flColX[FL_MAX];                      // column x (off: < -FL_COL_W)
int flGapY[FL_MAX], flGapH[FL_MAX];        // the gap's top and height
bool flPassed[FL_MAX];
float flSpeed = 0, flNextX = 0;
int flScore = 0;
unsigned long flFrameUs = 0, flStartUs = 0;

void flSpawn(float x) {
  for (int i = 0; i < FL_MAX; i++) {
    if (flColX[i] > -FL_COL_W) continue;
    flGapH[i] = max(52, 72 - flScore);
    flGapY[i] = FL_TOP + 14 + esp_random() % (FL_GROUND - FL_TOP - 28 - flGapH[i]);
    flColX[i] = x;
    flPassed[i] = false;
    break;
  }
  flNextX = x + FL_COL_W + 110 + esp_random() % 50;
}

void flDraw(uint16_t bird) {
  uint16_t sky = darkTheme ? gfx->color565(10, 20, 45) : gfx->color565(205, 230, 250);
  uint16_t col = darkTheme ? gfx->color565(70, 170, 110) : gfx->color565(40, 150, 80);
  uint16_t edge = darkTheme ? gfx->color565(40, 110, 70) : gfx->color565(25, 105, 55);
  gfx->fillRect(0, FL_TOP, SCREEN_WIDTH, FL_GROUND - FL_TOP, sky);
  for (int i = 0; i < FL_MAX; i++) {
    if (flColX[i] <= -FL_COL_W) continue;
    int x = (int)flColX[i], gb = flGapY[i] + flGapH[i];
    gfx->fillRect(x, FL_TOP, FL_COL_W, flGapY[i] - FL_TOP, col);
    gfx->fillRect(x, gb, FL_COL_W, FL_GROUND - gb, col);
    gfx->fillRect(x - 3, flGapY[i] - 8, FL_COL_W + 6, 8, edge);  // the lips round the gap
    gfx->fillRect(x - 3, gb, FL_COL_W + 6, 8, edge);
  }
  uint16_t ground = darkTheme ? gfx->color565(120, 90, 50) : gfx->color565(190, 150, 90);
  gfx->fillRect(0, FL_GROUND, SCREEN_WIDTH, 170 - FL_GROUND, ground);
  int y = (int)flY;
  gfx->fillCircle(FL_X, y, FL_R, bird);
  gfx->fillCircle(FL_X + 3, y - 2, 2, WHITE);                    // the eye
  gfx->fillTriangle(FL_X + 6, y, FL_X + 11, y + 2, FL_X + 6, y + 3, gfx->color565(255, 170, 0));  // the beak
  int wing = flVy < 0 ? -4 : 2;                                   // up when flapping
  gfx->fillTriangle(FL_X - 6, y, FL_X, y, FL_X - 4, y + wing, WHITE);
  gameFlushRows(FL_TOP, 170 - FL_TOP);
}

void flutterStart() {
  for (int i = 0; i < FL_MAX; i++) flColX[i] = -100;
  flY = (FL_TOP + FL_GROUND) / 2;
  flVy = FL_FLAP;
  flScore = 0;
  flSpeed = 85;
  flSpawn(SCREEN_WIDTH + 40);
  gfx->fillScreen(B_BG);
  gameHeader("Flutter");
  gameHeaderRight("0");
  showScreen();
  flStartUs = flFrameUs = micros();
}

String flWord(int n) {
  if (n >= 40) return "Born to fly";
  if (n >= 20) return "High flyer";
  if (n >= 10) return "Nice flying";
  if (n >= 3) return "Getting airborne";
  return "Bumped a column";
}

void flutterTick(unsigned long now) {
  unsigned long us = micros();
  if (us - flFrameUs < 16000) return;
  float dt = min(0.05f, (us - flFrameUs) / 1e6f);
  flFrameUs = us;
  flSpeed = min(150.0f, 85 + 2.0f * (us - flStartUs) / 1e6f);
  flVy += FL_GRAVITY * dt;
  flY += flVy * dt;
  if (flY < FL_TOP + FL_R) { flY = FL_TOP + FL_R; flVy = 0; }  // the sky's a ceiling, not a crash
  bool hit = flY > FL_GROUND - FL_R;
  for (int i = 0; i < FL_MAX; i++) {
    if (flColX[i] <= -FL_COL_W) continue;
    flColX[i] -= flSpeed * dt;
    int x = (int)flColX[i];
    if (!flPassed[i] && x + FL_COL_W < FL_X - FL_R) {
      flPassed[i] = true;
      flScore++;
      gameHeaderRight(String(flScore));
      gameFlushRows(0, GAME_HEAD_H);
    }
    // In the column's span (with its lips) but not inside the gap: a bump.
    if (FL_X + FL_R - 2 > x - 3 && FL_X - FL_R + 2 < x + FL_COL_W + 3 &&
        (flY - FL_R + 2 < flGapY[i] || flY + FL_R - 2 > flGapY[i] + flGapH[i])) hit = true;
    if (x + FL_COL_W + 4 < 0) flColX[i] = -100;
  }
  flNextX -= flSpeed * dt;
  if (flNextX < SCREEN_WIDTH + 4) flSpawn(SCREEN_WIDTH + 4);
  if (hit) {
    flDraw(gfx->color565(230, 40, 40));
    gameLed(255, 0, 0);
    delay(900);
    gameOver(flScore, String(flScore), flWord(flScore));
    return;
  }
  flDraw(gfx->color565(255, 210, 40));
}

void flutterPress(unsigned long pressUs) {
  flVy = FL_FLAP;
}
