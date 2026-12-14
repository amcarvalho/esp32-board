// game_lander.ino: Lander. Hold BOOT to fire the engine, let go to fall.
// Touch down on the pad slower than the safe speed (the speed turns green)
// before the fuel runs out. Each landing scores points for the fuel left
// and how gently you landed, and the next one starts higher and faster,
// with stronger gravity and less fuel. One crash and it's over.

const int LA_X = 160;                       // the ship stays above the pad
const int LA_GROUND = 158;
const float LA_SAFE = 30;                   // px/s
const float LA_THRUST = 75;                 // px/s²
enum LanderStage { LA_FLY, LA_SHOW };
LanderStage laStage = LA_FLY;
int laLevel = 0;
long laPoints = 0;
float laY = 0, laVy = 0, laFuel = 0, laGravity = 0;
bool laLanded = false;
unsigned long laFrameUs = 0, laAt = 0;
uint8_t laStars[24][2];

void laNewLevel() {
  laStage = LA_FLY;
  laY = GAME_HEAD_H + 22;
  laVy = 18 + 5 * min(laLevel, 10);
  laGravity = 24 + 4 * min(laLevel, 10);
  laFuel = max(35, 100 - 6 * laLevel);
  for (int i = 0; i < 24; i++) {
    laStars[i][0] = esp_random() % SCREEN_WIDTH;
    laStars[i][1] = GAME_HEAD_H + 2 + esp_random() % (LA_GROUND - GAME_HEAD_H - 20);
  }
}

void laDraw(bool flame, const String &msg, uint16_t msgColour) {
  uint16_t sky = darkTheme ? BLACK : gfx->color565(20, 24, 45);
  gfx->fillRect(0, GAME_HEAD_H + 1, SCREEN_WIDTH, 170 - GAME_HEAD_H - 1, sky);
  for (int i = 0; i < 24; i++) gfx->drawPixel(laStars[i][0], laStars[i][1], gfx->color565(180, 180, 200));
  uint16_t rock = gfx->color565(110, 110, 120);
  for (int x = 0; x < SCREEN_WIDTH; x += 4) {  // bumpy ground, flat at the pad
    int h = abs(x - LA_X) < 30 ? 0 : (int)(6 + 5 * sin(x * 0.07) + 3 * sin(x * 0.23));
    gfx->fillRect(x, LA_GROUND - h, 4, 170 - LA_GROUND + h, rock);
  }
  gfx->fillRect(LA_X - 26, LA_GROUND - 2, 52, 4, gfx->color565(255, 200, 40));  // the pad
  // The ship: a body, a window, legs.
  int y = (int)laY;
  uint16_t hull = gfx->color565(220, 225, 235);
  gfx->fillRoundRect(LA_X - 9, y - 18, 18, 14, 4, hull);
  gfx->fillCircle(LA_X, y - 12, 3, gfx->color565(80, 160, 255));
  gfx->drawLine(LA_X - 7, y - 4, LA_X - 12, y, hull);
  gfx->drawLine(LA_X + 7, y - 4, LA_X + 12, y, hull);
  gfx->fillRect(LA_X - 4, y - 4, 8, 3, gfx->color565(150, 150, 160));
  if (flame) {
    int len = 6 + esp_random() % 6;
    gfx->fillTriangle(LA_X - 4, y - 1, LA_X + 4, y - 1, LA_X, y - 1 + len, gfx->color565(255, 150, 30));
    gfx->fillTriangle(LA_X - 2, y - 1, LA_X + 2, y - 1, LA_X, y - 1 + len / 2, gfx->color565(255, 240, 120));
  }
  // Speed and fuel, top left.
  bool safe = laVy < LA_SAFE;
  drawTextCentredY(gfx, FONT_PILL, "Speed " + String((int)max(0.0f, laVy)), 10, GAME_HEAD_H + 6, 14,
                   safe ? gfx->color565(60, 220, 110) : gfx->color565(255, 90, 80));
  drawTextCentredY(gfx, FONT_PILL_SM, "FUEL", 10, GAME_HEAD_H + 26, 10, gfx->color565(190, 190, 200));
  gfx->drawRect(44, GAME_HEAD_H + 26, 62, 10, gfx->color565(190, 190, 200));
  gfx->fillRect(45, GAME_HEAD_H + 27, (int)(laFuel * 0.6), 8, laFuel < 20 ? gfx->color565(255, 90, 80) : gfx->color565(250, 200, 40));
  String lv = "Landing " + String(laLevel + 1);
  gfx->setFont(FONT_PILL_SM);
  drawTextCentredY(gfx, FONT_PILL_SM, lv, SCREEN_WIDTH - 10 - textWidth(gfx, lv), GAME_HEAD_H + 6, 12, gfx->color565(190, 190, 200));
  if (msg.length()) gameCentred(FONT_NOTE_M, msg, 70, 20, msgColour);
  gameFlushRows(GAME_HEAD_H + 1, 170 - GAME_HEAD_H - 1);
}

void landerStart() {
  laLevel = 0;
  laPoints = 0;
  gfx->fillScreen(B_BG);
  gameHeader("Lander");
  gameHeaderRight("0");
  showScreen();
  laNewLevel();
  laFrameUs = micros();
}

String laWord(int landings) {
  if (landings >= 10) return "Ace pilot";
  if (landings >= 5) return "Smooth touchdowns";
  if (landings >= 2) return "Steady hands";
  if (landings >= 1) return "The Eagle has landed";
  return "Crater";
}

void landerTick(unsigned long now) {
  unsigned long us = micros();
  if (us - laFrameUs < 20000) return;
  float dt = min(0.05f, (us - laFrameUs) / 1e6f);
  laFrameUs = us;
  if (laStage == LA_SHOW) {
    if ((long)(now - laAt) < 0) return;
    gameLed(0, 0, 0);
    if (!laLanded) { gameOver(laPoints, String(laPoints), String(laLevel) + (laLevel == 1 ? " landing  \xC2\xB7  " : " landings  \xC2\xB7  ") + laWord(laLevel)); return; }
    laNewLevel();
    return;
  }
  bool burn = gameRawDown && laFuel > 0;
  if (burn) {
    laVy -= LA_THRUST * dt;
    laFuel = max(0.0f, laFuel - 22 * dt);
  }
  laVy += laGravity * dt;
  laY += laVy * dt;
  if (laY < GAME_HEAD_H + 22) { laY = GAME_HEAD_H + 22; laVy = max(0.0f, laVy); }
  if (laY >= LA_GROUND - 2) {
    laY = LA_GROUND - 2;
    laLanded = laVy < LA_SAFE;
    laStage = LA_SHOW;
    laAt = now + 1500;
    if (laLanded) {
      int got = 100 + (int)laFuel + (int)((LA_SAFE - laVy) * 3);
      laPoints += got;
      laLevel++;
      gameHeaderRight(String(laPoints));
      gameFlushRows(0, GAME_HEAD_H);
      gameLed(0, 255, 60);
      laDraw(false, "Landed!  +" + String(got), gfx->color565(60, 220, 110));
    } else {
      gameLed(255, 0, 0);
      laDraw(false, "Crashed at " + String((int)laVy), gfx->color565(255, 90, 80));
    }
    return;
  }
  laDraw(burn, "", 0);
}

// The engine runs while BOOT is down (landerTick reads it); a press alone does nothing more.
void landerPress(unsigned long pressUs) {
  gamePressAt = millis();
}
