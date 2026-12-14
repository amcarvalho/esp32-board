// game_penalty.ino: Penalty shootout. A marker sweeps across the goal
// (bobbing up and down); press to shoot at it. The keeper dives as you
// kick: sometimes the right way, more often as you score more, and further
// as the goals go in. Outside the posts is wide. Three misses (saved or
// wide) and it's over; the score is the goals scored.

const int PE_L = 70, PE_R = 250;          // the posts' inner edges
const int PE_BAR = 40, PE_LINE = 100;     // crossbar and goal line
const int PE_SPOT_X = 160, PE_SPOT_Y = 150;
const int PE_MISSES = 3;
enum PenStage { PE_AIM, PE_KICK, PE_SHOW };
PenStage peStage = PE_AIM;
int peGoals = 0, peMisses = 0;
float pePhase = 0, peBob = 0;             // the marker's sweep and bob
float peTx = 0, peTy = 0;                 // where the shot goes
float peKeeper = 160, peDive = 160;       // the keeper's x now, and where he's diving
unsigned long peFrameUs = 0, peAt = 0, peKickAt = 0;
String peWord;
uint16_t peWordColour;

float peMarkX() { return 160 + 108 * sin(pePhase); }   // 52..268: past the posts too
float peMarkY() { return 70 + 22 * sin(peBob); }

void peDraw(float bx, float by, float br, bool marker) {
  uint16_t sky = darkTheme ? gfx->color565(12, 18, 36) : gfx->color565(200, 225, 245);
  uint16_t grass = darkTheme ? gfx->color565(25, 95, 45) : gfx->color565(90, 170, 80);
  uint16_t net = darkTheme ? gfx->color565(70, 80, 95) : gfx->color565(225, 230, 235);
  gfx->fillRect(0, GAME_HEAD_H + 1, SCREEN_WIDTH, PE_LINE - GAME_HEAD_H - 1, sky);
  gfx->fillRect(0, PE_LINE, SCREEN_WIDTH, 170 - PE_LINE, grass);
  for (int x = PE_L; x <= PE_R; x += 12) gfx->drawFastVLine(x, PE_BAR, PE_LINE - PE_BAR, net);
  for (int y = PE_BAR; y <= PE_LINE; y += 10) gfx->drawFastHLine(PE_L, y, PE_R - PE_L, net);
  gfx->fillRect(PE_L - 4, PE_BAR - 4, 4, PE_LINE - PE_BAR + 4, WHITE);   // posts and bar
  gfx->fillRect(PE_R, PE_BAR - 4, 4, PE_LINE - PE_BAR + 4, WHITE);
  gfx->fillRect(PE_L - 4, PE_BAR - 4, PE_R - PE_L + 8, 4, WHITE);
  gfx->drawFastHLine(0, PE_LINE, SCREEN_WIDTH, WHITE);
  gfx->fillCircle(PE_SPOT_X, PE_SPOT_Y + 6, 2, WHITE);                    // the spot
  // The keeper: standing, or flat out when diving far.
  uint16_t kit = gfx->color565(250, 200, 30), skin = gfx->color565(230, 180, 140);
  int kx = (int)peKeeper, lean = (int)(peKeeper - 160);
  if (abs(lean) > 30) {
    int dir = lean > 0 ? 1 : -1;
    gfx->fillRoundRect(kx - 17, PE_LINE - 30, 34, 13, 5, kit);
    gfx->fillCircle(kx + dir * 21, PE_LINE - 24, 6, skin);
  } else {
    gfx->fillRoundRect(kx - 9, PE_LINE - 36, 18, 28, 4, kit);
    gfx->fillRect(kx - 8, PE_LINE - 8, 5, 8, gfx->color565(40, 40, 40));
    gfx->fillRect(kx + 3, PE_LINE - 8, 5, 8, gfx->color565(40, 40, 40));
    gfx->fillCircle(kx, PE_LINE - 42, 6, skin);
    gfx->fillRect(kx - 15, PE_LINE - 34, 6, 14, kit);  // arms out
    gfx->fillRect(kx + 9, PE_LINE - 34, 6, 14, kit);
  }
  if (marker) {
    int mx = (int)peMarkX(), my = (int)peMarkY();
    uint16_t m = gameAccent();
    gfx->drawCircle(mx, my, 7, m);
    gfx->drawCircle(mx, my, 6, m);
    gfx->drawFastHLine(mx - 10, my, 6, m);
    gfx->drawFastHLine(mx + 5, my, 6, m);
    gfx->drawFastVLine(mx, my - 10, 6, m);
    gfx->drawFastVLine(mx, my + 5, 6, m);
  }
  gfx->fillCircle((int)bx, (int)by, (int)br, WHITE);  // the ball
  gfx->drawCircle((int)bx, (int)by, (int)br, gfx->color565(60, 60, 60));
  for (int i = 0; i < PE_MISSES; i++) {  // misses left, bottom left
    if (i < peMisses) gfx->drawCircle(14 + i * 14, 160, 4, WHITE);
    else gfx->fillCircle(14 + i * 14, 160, 4, WHITE);
  }
  if (peStage == PE_SHOW) gameCentred(FONT_NOTE_L, peWord, 116, 26, peWordColour);
  gameFlushRows(GAME_HEAD_H + 1, 170 - GAME_HEAD_H - 1);
}

void penaltyStart() {
  peGoals = peMisses = 0;
  peStage = PE_AIM;
  pePhase = (esp_random() % 628) / 100.0;
  peKeeper = 160;
  gfx->fillScreen(B_BG);
  gameHeader("Penalty shootout");
  gameHeaderRight("0");
  showScreen();
  peFrameUs = micros();
}

String peEndWord(int goals) {
  if (goals >= 20) return "Golden boot";
  if (goals >= 10) return "Ice cold";
  if (goals >= 5) return "Calm from the spot";
  if (goals >= 1) return "On the scoresheet";
  return "The keeper's day";
}

void penaltyTick(unsigned long now) {
  unsigned long us = micros();
  if (us - peFrameUs < 20000) return;
  float dt = min(0.05f, (us - peFrameUs) / 1e6f);
  peFrameUs = us;
  if (peStage == PE_AIM) {
    if (now - gamePressAt > 30000) { endGame(false); return; }
    pePhase += (1.6 + 0.08 * min(peGoals, 20)) * dt;
    peBob += 2.3 * dt;
    peDraw(PE_SPOT_X, PE_SPOT_Y, 6, true);
  } else if (peStage == PE_KICK) {
    float t = min(1.0f, (now - peKickAt) / 450.0f);
    peKeeper = 160 + (peDive - 160) * min(1.0f, t * 1.3f);
    peDraw(PE_SPOT_X + (peTx - PE_SPOT_X) * t, PE_SPOT_Y + (peTy - PE_SPOT_Y) * t, 6 - 2 * t, false);
    if (t >= 1) {
      // Wide, saved or in.
      float reach = min(30.0f, 18 + 0.8f * peGoals);
      bool wide = peTx < PE_L || peTx > PE_R;
      bool post = !wide && (peTx < PE_L + 3 || peTx > PE_R - 3);
      bool saved = !wide && fabs(peTx - peKeeper) < reach && peTy > PE_BAR + 6;
      if (wide || post) { peWord = post ? "Off the post!" : "Wide!"; peMisses++; peWordColour = WHITE; gameLed(255, 80, 0); }
      else if (saved) { peWord = "Saved!"; peMisses++; peWordColour = gfx->color565(255, 210, 40); gameLed(255, 0, 0); }
      else { peWord = "GOAL!"; peGoals++; peWordColour = WHITE; gameLed(0, 255, 60); gameHeaderRight(String(peGoals)); gameFlushRows(0, GAME_HEAD_H); }
      peStage = PE_SHOW;
      peAt = now + 1100;
      peDraw(peTx, peTy, 4, false);
    }
  } else if (peStage == PE_SHOW && (long)(now - peAt) >= 0) {
    gameLed(0, 0, 0);
    if (peMisses >= PE_MISSES) { gameOver(peGoals, String(peGoals), peEndWord(peGoals)); return; }
    peStage = PE_AIM;
    peKeeper = 160;
  }
}

void penaltyPress(unsigned long pressUs) {
  if (peStage != PE_AIM) return;
  peTx = peMarkX();
  peTy = peMarkY();
  // The keeper guesses: the right way more often as the goals go in.
  float guess = min(0.65f, 0.3f + 0.03f * peGoals);
  if ((esp_random() % 1000) / 1000.0 < guess) peDive = constrain(peTx, (float)PE_L + 20, (float)PE_R - 20);
  else peDive = PE_L + 20 + esp_random() % (PE_R - PE_L - 40);
  peStage = PE_KICK;
  peKickAt = millis();
}
