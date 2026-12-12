// game_golf.ino: Mini golf. Nine holes seen from above. The arrow spins
// round the ball: press to stop it, then press again to stop the power
// bar; the ball rolls, bouncing off the walls, and drops in the cup if
// it's not going too fast. Eight strokes on a hole and you pick up. The
// score is the strokes for the round (lower is better).

const int GO_HOLES = 9, GO_MAX_STROKES = 8;
const int GO_L = 8, GO_T = GAME_HEAD_H + 4, GO_R = 312, GO_B = 166;  // the course's edge
const int GO_BALL = 4, GO_CUP = 6;
// Each hole: start x, y, cup x, y, then up to 4 walls (x, y, w, h; w 0: none).
const int16_t GO_COURSE[GO_HOLES][20] = {
  {40, 97, 280, 97, 0},
  {40, 60, 280, 60, 150, 28, 12, 92},
  {40, 140, 280, 140, 150, 74, 12, 92},
  {40, 50, 280, 145, 110, 28, 12, 97, 200, 70, 12, 96},
  {40, 97, 280, 97, 130, 70, 60, 54},
  {40, 140, 285, 45, 160, 28, 12, 57, 160, 110, 12, 56},
  {40, 97, 255, 97, 220, 60, 70, 10, 220, 124, 70, 10, 280, 60, 10, 74},
  {40, 150, 290, 150, 90, 28, 12, 102, 170, 64, 12, 102, 250, 28, 12, 102},
  {40, 140, 285, 60, 100, 40, 30, 30, 160, 110, 30, 30, 220, 50, 30, 30},
};
enum GolfStage { GO_AIM, GO_POWER, GO_ROLL, GO_SUNK };
GolfStage goStage = GO_AIM;
int goHole = 0, goStrokes = 0, goTotal = 0;
float goX = 0, goY = 0, goVx = 0, goVy = 0;
float goAngle = 0, goPower = 0, goPowerDir = 1;
unsigned long goFrameUs = 0, goAt = 0;

int goWalls() {
  int n = 0;
  while (n < 4 && GO_COURSE[goHole][4 + n * 4 + 2]) n++;
  return n;
}

void goDraw() {
  uint16_t grass = darkTheme ? gfx->color565(30, 100, 50) : gfx->color565(110, 190, 100);
  uint16_t wall = darkTheme ? gfx->color565(150, 110, 70) : gfx->color565(130, 90, 50);
  gfx->fillRect(0, GAME_HEAD_H + 1, SCREEN_WIDTH, 170 - GAME_HEAD_H - 1, B_BG);
  gfx->fillRoundRect(GO_L, GO_T, GO_R - GO_L, GO_B - GO_T, 8, grass);
  gfx->drawRoundRect(GO_L, GO_T, GO_R - GO_L, GO_B - GO_T, 8, wall);
  const int16_t *h = GO_COURSE[goHole];
  for (int i = 0; i < goWalls(); i++) gfx->fillRect(h[4 + i * 4], h[5 + i * 4], h[6 + i * 4], h[7 + i * 4], wall);
  gfx->fillCircle(h[2], h[3], GO_CUP, BLACK);                       // the cup and its flag
  gfx->drawFastVLine(h[2], h[3] - 20, 20, WHITE);
  gfx->fillTriangle(h[2], h[3] - 20, h[2] + 10, h[3] - 16, h[2], h[3] - 12, gfx->color565(230, 40, 40));
  if (goStage == GO_AIM || goStage == GO_POWER) {
    float len = goStage == GO_POWER ? 14 + goPower * 0.5 : 30;
    int ex = goX + cos(goAngle) * len, ey = goY + sin(goAngle) * len;
    gfx->drawLine(goX, goY, ex, ey, WHITE);
    gfx->drawLine(goX + 1, goY, ex + 1, ey, WHITE);
    gfx->fillCircle(ex, ey, 2, WHITE);
  }
  if (goStage == GO_POWER) {  // the power bar, bottom left
    gfx->fillRect(GO_L + 8, GO_B - 14, 80, 8, gfx->color565(40, 40, 40));
    gfx->fillRect(GO_L + 8, GO_B - 14, (int)(goPower * 0.8), 8, goPower > 80 ? gfx->color565(240, 60, 50) : gfx->color565(250, 200, 40));
  }
  if (goStage != GO_SUNK) gfx->fillCircle((int)goX, (int)goY, GO_BALL, WHITE);
  gameFlushRows(GAME_HEAD_H + 1, 170 - GAME_HEAD_H - 1);
}

void goHeader() {
  gameHeaderRight("Hole " + String(goHole + 1) + "  \xC2\xB7  " + String(goTotal + goStrokes));
  gameFlushRows(0, GAME_HEAD_H);
}

void goTee() {
  goX = GO_COURSE[goHole][0];
  goY = GO_COURSE[goHole][1];
  goStrokes = 0;
  goStage = GO_AIM;
  goAngle = 0;
  goHeader();
}

void golfStart() {
  goHole = 0;
  goTotal = 0;
  gfx->fillScreen(B_BG);
  gameHeader("Mini golf");
  showScreen();
  goTee();
  goFrameUs = micros();
}

// Bounce off a wall the ball overlaps (rect x, y, w, h): back out along
// the shallower side and reverse that way's speed.
void goBounce(float x, float y, float w, float h) {
  float l = goX + GO_BALL - x, r = x + w - (goX - GO_BALL), t = goY + GO_BALL - y, b = y + h - (goY - GO_BALL);
  if (l <= 0 || r <= 0 || t <= 0 || b <= 0) return;
  float m = min(min(l, r), min(t, b));
  if (m == l) { goX -= l; goVx = -fabs(goVx) * 0.8; }
  else if (m == r) { goX += r; goVx = fabs(goVx) * 0.8; }
  else if (m == t) { goY -= t; goVy = -fabs(goVy) * 0.8; }
  else { goY += b; goVy = fabs(goVy) * 0.8; }
}

String goWord(int strokes) {
  if (strokes <= 18) return "Hole-in-one hero";
  if (strokes <= 24) return "Under par";
  if (strokes <= 32) return "Steady round";
  if (strokes <= 45) return "Lots of putting";
  return "Into the water...";
}

void goNextHole() {
  goTotal += goStrokes;
  goHole++;
  if (goHole >= GO_HOLES) { gameOver(goTotal, String(goTotal), "strokes  \xC2\xB7  " + goWord(goTotal)); return; }
  goTee();
}

void golfTick(unsigned long now) {
  unsigned long us = micros();
  if (us - goFrameUs < 16000) return;
  float dt = min(0.05f, (us - goFrameUs) / 1e6f);
  goFrameUs = us;
  if (now - gamePressAt > 30000) { gameOver(min(200, goTotal + 99), "Gone", "Nobody's playing"); return; }
  if (goStage == GO_AIM) {
    goAngle = fmod(goAngle + 2.4 * dt, 2 * PI);
  } else if (goStage == GO_POWER) {
    goPower += goPowerDir * 110 * dt;
    if (goPower > 100) { goPower = 100; goPowerDir = -1; }
    if (goPower < 0) { goPower = 0; goPowerDir = 1; }
  } else if (goStage == GO_ROLL) {
    const int16_t *h = GO_COURSE[goHole];
    for (int step = 0; step < 4; step++) {  // small steps: no tunnelling through walls
      float sdt = dt / 4;
      goX += goVx * sdt;
      goY += goVy * sdt;
      if (goX < GO_L + GO_BALL) { goX = GO_L + GO_BALL; goVx = fabs(goVx) * 0.8; }
      if (goX > GO_R - GO_BALL) { goX = GO_R - GO_BALL; goVx = -fabs(goVx) * 0.8; }
      if (goY < GO_T + GO_BALL) { goY = GO_T + GO_BALL; goVy = fabs(goVy) * 0.8; }
      if (goY > GO_B - GO_BALL) { goY = GO_B - GO_BALL; goVy = -fabs(goVy) * 0.8; }
      for (int i = 0; i < goWalls(); i++) goBounce(h[4 + i * 4], h[5 + i * 4], h[6 + i * 4], h[7 + i * 4]);
      float speed = sqrt(goVx * goVx + goVy * goVy);
      float dx = goX - h[2], dy = goY - h[3];
      if (dx * dx + dy * dy < GO_CUP * GO_CUP && speed < 270) {  // in!
        goStage = GO_SUNK;
        goAt = now + 1200;
        gameLed(0, 255, 60);
        goDraw();
        String word = goStrokes == 1 ? "Hole in one!" : String(goStrokes) + " strokes";
        gfx->fillRect(80, 80, 160, 30, B_BG);
        gameCentred(FONT_NOTE_M, word, 85, 20, B_TEXT);
        gameFlushRows(80, 30);
        return;
      }
    }
    float speed = sqrt(goVx * goVx + goVy * goVy);
    float slow = max(0.0f, speed - 170 * dt);  // the grass slows it
    if (slow < 6) {
      goVx = goVy = 0;
      if (goStrokes >= GO_MAX_STROKES) {  // pick up
        goStrokes = GO_MAX_STROKES;
        goStage = GO_SUNK;
        goAt = now + 1000;
        goHeader();
        return;
      }
      goStage = GO_AIM;
    } else {
      goVx *= slow / speed;
      goVy *= slow / speed;
    }
  } else if (goStage == GO_SUNK) {
    if ((long)(now - goAt) >= 0) { gameLed(0, 0, 0); goNextHole(); }
    return;
  }
  goDraw();
}

void golfPress(unsigned long pressUs) {
  if (goStage == GO_AIM) {
    goStage = GO_POWER;
    goPower = 0;
    goPowerDir = 1;
  } else if (goStage == GO_POWER) {
    float v = 40 + goPower * 4.2;
    goVx = cos(goAngle) * v;
    goVy = sin(goAngle) * v;
    goStrokes++;
    goStage = GO_ROLL;
    goHeader();
  }
}
