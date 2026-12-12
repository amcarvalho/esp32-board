// game_catapult.ino: Catapult. Wooden towers stand on the right with
// targets on and in them. Press to stop the swinging aim, press again to
// stop the power bar, and the stone flies. It smashes the blocks it hits
// (slowing down with each) and pops targets; whatever is left without
// support falls, and a target that falls two blocks or more pops too.
// Three stones a level; clear the targets for a bonus for each stone left
// and a harder level. The score is points.

const int CA_CELL = 12, CA_COLS = 10, CA_ROWS = 9;
const int CA_X0 = 190;                     // the structure's left edge
const int CA_GROUND = 158;
const int CA_SX = 36, CA_SY = 136;         // where the stone leaves the catapult
const int CA_STONES = 3;
const float CA_G = 380;
enum CatStage { CA_AIM, CA_POWER, CA_FLY, CA_SETTLE, CA_PAUSE };
CatStage caStage = CA_AIM;
uint8_t caGrid[CA_COLS][CA_ROWS];          // 0 empty, 1 wood, 2 target; row 0 on the ground
int caLevel = 0, caStones = 0, caTargets = 0;
long caPoints = 0;
float caAngle = 0, caAngleDir = 1, caPower = 0, caPowerDir = 1;
float caX = 0, caY = 0, caVx = 0, caVy = 0;
uint8_t caFall[CA_COLS][CA_ROWS];          // rows fallen this settle, per cell
unsigned long caFrameUs = 0, caAt = 0;
String caMsg;

int caCellX(int c) { return CA_X0 + c * CA_CELL; }
int caCellY(int r) { return CA_GROUND - (r + 1) * CA_CELL; }

// A level: a few towers, taller and with more targets as levels go on.
void caBuild() {
  memset(caGrid, 0, sizeof caGrid);
  int towers = min(4, 2 + caLevel / 2);
  int c = 0;
  caTargets = 0;
  for (int t = 0; t < towers && c < CA_COLS; t++) {
    int w = 1 + esp_random() % 2, h = 2 + esp_random() % min(CA_ROWS - 2, 3 + caLevel);
    if (c + w > CA_COLS) w = CA_COLS - c;
    for (int x = c; x < c + w; x++)
      for (int y = 0; y < h; y++) caGrid[x][y] = 1;
    caGrid[c][h] = 2;  // a target on top
    caTargets++;
    if (h > 3 && caLevel > 0 && esp_random() % 2) { caGrid[c][h / 2] = 2; caTargets++; }  // one inside
    c += w + 1 + esp_random() % 2;
  }
}

void caDraw(bool stone) {
  uint16_t sky = darkTheme ? gfx->color565(15, 20, 40) : gfx->color565(215, 235, 250);
  uint16_t ground = darkTheme ? gfx->color565(60, 110, 50) : gfx->color565(110, 180, 90);
  uint16_t wood = darkTheme ? gfx->color565(190, 130, 70) : gfx->color565(170, 110, 50);
  uint16_t grain = darkTheme ? gfx->color565(130, 85, 40) : gfx->color565(120, 75, 30);
  uint16_t gold = gfx->color565(255, 200, 40);
  gfx->fillRect(0, GAME_HEAD_H + 1, SCREEN_WIDTH, CA_GROUND - GAME_HEAD_H - 1, sky);
  gfx->fillRect(0, CA_GROUND, SCREEN_WIDTH, 170 - CA_GROUND, ground);
  for (int c = 0; c < CA_COLS; c++)
    for (int r = 0; r < CA_ROWS; r++) {
      int x = caCellX(c), y = caCellY(r);
      if (caGrid[c][r] == 1) {
        gfx->fillRect(x, y, CA_CELL - 1, CA_CELL - 1, wood);
        gfx->drawRect(x, y, CA_CELL - 1, CA_CELL - 1, grain);
      } else if (caGrid[c][r] == 2) {
        gfx->fillCircle(x + 5, y + 6, 5, gold);
        gfx->drawCircle(x + 5, y + 6, 3, gfx->color565(200, 120, 0));
      }
    }
  // The catapult: a Y on a post.
  uint16_t frame = darkTheme ? gfx->color565(150, 100, 60) : gfx->color565(110, 70, 35);
  gfx->fillRect(CA_SX - 2, CA_SY + 6, 4, CA_GROUND - CA_SY - 6, frame);
  gfx->drawLine(CA_SX, CA_SY + 6, CA_SX - 7, CA_SY - 6, frame);
  gfx->drawLine(CA_SX + 1, CA_SY + 6, CA_SX + 8, CA_SY - 6, frame);
  if (caStage == CA_AIM || caStage == CA_POWER) {
    float len = caStage == CA_POWER ? 16 + caPower * 0.45 : 34;
    int ex = CA_SX + cos(caAngle) * len, ey = CA_SY - sin(caAngle) * len;
    gfx->drawLine(CA_SX, CA_SY, ex, ey, B_TEXT);
    gfx->fillCircle(ex, ey, 2, B_TEXT);
  }
  if (caStage == CA_POWER) {
    gfx->fillRect(8, CA_GROUND + 3, 80, 7, gfx->color565(40, 40, 40));
    gfx->fillRect(8, CA_GROUND + 3, (int)(caPower * 0.8), 7, caPower > 80 ? gfx->color565(240, 60, 50) : gfx->color565(250, 200, 40));
  }
  uint16_t grey = gfx->color565(150, 150, 160);
  if (stone) gfx->fillCircle((int)caX, (int)caY, 4, grey);
  else if (caStage == CA_AIM || caStage == CA_POWER) gfx->fillCircle(CA_SX, CA_SY, 4, grey);
  // Level and stones, top left of the sky.
  String info = "Level " + String(caLevel + 1) + "   Stones ";
  drawTextCentredY(gfx, FONT_SMALL, info, 8, GAME_HEAD_H + 4, 12, B_DIM);
  gfx->setFont(FONT_SMALL);
  int sx = 8 + textWidth(gfx, info) + 10;
  for (int i = 0; i < CA_STONES; i++) {
    if (i < caStones) gfx->fillCircle(sx + i * 10, GAME_HEAD_H + 10, 3, grey);
    else gfx->drawCircle(sx + i * 10, GAME_HEAD_H + 10, 3, B_DIM);
  }
  if (caMsg.length()) gameCentred(FONT_NOTE_M, caMsg, 60, 20, B_TEXT);
  gameFlushRows(GAME_HEAD_H + 1, 170 - GAME_HEAD_H - 1);
}

void caScore() {
  gameHeaderRight(String(caPoints));
  gameFlushRows(0, GAME_HEAD_H);
}

void caReady() {
  caStage = CA_AIM;
  caAngle = 0.3;
  caAngleDir = 1;
  caMsg = "";
}

void catapultStart() {
  caLevel = 0;
  caPoints = 0;
  caStones = CA_STONES;
  caBuild();
  gfx->fillScreen(B_BG);
  gameHeader("Catapult");
  caScore();
  showScreen();
  caReady();
  caFrameUs = micros();
}

void caPop(int c, int r) {
  caGrid[c][r] = 0;
  caTargets--;
  caPoints += 500;
  gameLed(255, 200, 0);
}

// One step of falling: every block or target with nothing under it drops
// a row. Returns whether anything moved.
bool caFallStep() {
  bool moved = false;
  for (int c = 0; c < CA_COLS; c++)
    for (int r = 1; r < CA_ROWS; r++)
      if (caGrid[c][r] && !caGrid[c][r - 1]) {
        caGrid[c][r - 1] = caGrid[c][r];
        caFall[c][r - 1] = caFall[c][r] + 1;
        caGrid[c][r] = 0;
        caFall[c][r] = 0;
        moved = true;
      }
  return moved;
}

String caWord(int level) {
  if (level >= 8) return "Siege master";
  if (level >= 5) return "Demolition expert";
  if (level >= 3) return "Good shooting";
  if (level >= 1) return "One level down";
  return "Keep aiming";
}

void catapultTick(unsigned long now) {
  unsigned long us = micros();
  if (us - caFrameUs < 16000) return;
  float dt = min(0.05f, (us - caFrameUs) / 1e6f);
  caFrameUs = us;
  if (caStage == CA_AIM) {
    if (now - gamePressAt > 30000) { gameOver(caPoints, String(caPoints), "Gone quiet..."); return; }
    caAngle += caAngleDir * 1.1 * dt;
    if (caAngle > 1.35) { caAngle = 1.35; caAngleDir = -1; }
    if (caAngle < 0.15) { caAngle = 0.15; caAngleDir = 1; }
    caDraw(false);
  } else if (caStage == CA_POWER) {
    caPower += caPowerDir * 100 * dt;
    if (caPower > 100) { caPower = 100; caPowerDir = -1; }
    if (caPower < 0) { caPower = 0; caPowerDir = 1; }
    caDraw(false);
  } else if (caStage == CA_FLY) {
    bool done = false;
    for (int step = 0; step < 4 && !done; step++) {
      float sdt = dt / 4;
      caVy += CA_G * sdt;
      caX += caVx * sdt;
      caY += caVy * sdt;
      if (caX > SCREEN_WIDTH + 10 || caY >= CA_GROUND - 3) { done = true; break; }
      int c = ((int)caX - CA_X0) / CA_CELL, r = (CA_GROUND - (int)caY) / CA_CELL;
      if (caX >= CA_X0 && c < CA_COLS && r >= 0 && r < CA_ROWS && caGrid[c][r]) {
        if (caGrid[c][r] == 2) { caPop(c, r); caVx *= 0.85; caVy *= 0.85; }
        else { caGrid[c][r] = 0; caPoints += 50; caVx *= 0.55; caVy *= 0.55; }
        caScore();
        if (sqrt(caVx * caVx + caVy * caVy) < 110) done = true;
      }
    }
    if (done) {
      caStage = CA_SETTLE;
      memset(caFall, 0, sizeof caFall);
      caAt = now;
    }
    caDraw(!done);
  } else if (caStage == CA_SETTLE) {
    if (now - caAt < 70) return;
    caAt = now;
    if (caFallStep()) { caDraw(false); return; }
    // Settled: targets that fell two rows or more pop.
    for (int c = 0; c < CA_COLS; c++)
      for (int r = 0; r < CA_ROWS; r++)
        if (caGrid[c][r] == 2 && caFall[c][r] >= 2) caPop(c, r);
    caScore();
    caStones--;
    if (caTargets <= 0) {
      caPoints += 300L * caStones;
      caScore();
      caMsg = "Level cleared!";
      gameLed(0, 255, 60);
    } else if (caStones <= 0) {
      caMsg = "Out of stones";
      gameLed(255, 0, 0);
    }
    caStage = CA_PAUSE;
    caAt = now + (caMsg.length() ? 1400 : 300);
    caDraw(false);
  } else if (caStage == CA_PAUSE && (long)(now - caAt) >= 0) {
    gameLed(0, 0, 0);
    if (caTargets <= 0) {
      caLevel++;
      caStones = CA_STONES;
      caBuild();
    } else if (caStones <= 0) {
      gameOver(caPoints, String(caPoints), "Level " + String(caLevel + 1) + "  \xC2\xB7  " + caWord(caLevel));
      return;
    }
    caReady();
  }
}

void catapultPress(unsigned long pressUs) {
  if (caStage == CA_AIM) {
    caStage = CA_POWER;
    caPower = 0;
    caPowerDir = 1;
  } else if (caStage == CA_POWER) {
    float v = 170 + caPower * 2.7;
    caX = CA_SX;
    caY = CA_SY;
    caVx = cos(caAngle) * v;
    caVy = -sin(caAngle) * v;
    caStage = CA_FLY;
  }
}
