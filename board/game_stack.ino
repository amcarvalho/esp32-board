// game_stack.ino: Stack. A block slides back and forth above the tower;
// BOOT drops it. What sticks out past the block below is cut off, so the
// blocks get narrower, and each one slides a little faster. Dropped within
// a few pixels: a perfect drop, nothing cut. Missing the tower ends it; the
// score is the number of blocks placed. Each frame only the moving block's
// row is sent to the screen (fast); a drop redraws the whole tower.

const int ST_BH = 12;                 // block height
const int ST_TOP = GAME_HEAD_H + 2;   // the playfield starts here
const int ST_ROWS = 9;                // rows shown below the moving one
const int ST_PERFECT = 3;             // this close: a perfect drop
const int ST_KEEP = 16;               // rows remembered (a ring)
int stX[ST_KEEP], stW[ST_KEEP];       // placed blocks, by row % ST_KEEP
int stHeight = 0;                     // rows placed (the base is row 0)
float stPos = 0, stSpeed = 0;         // the moving block: x, px/s (signed)
int stWidth = 0;
unsigned long stFrameUs = 0;

int stScore() { return stHeight - 1; }
int stShift() { return max(0, stHeight - ST_ROWS); }
int stY(int row) { return 170 - (row - stShift() + 1) * ST_BH; }
uint16_t stColour(int row) { return gameHue(row * 23); }

void stDrawBlock(int row, int x, int w, uint16_t c) {
  int y = stY(row);
  if (y + ST_BH <= ST_TOP) return;
  gfx->fillRect(x, y, w, ST_BH - 1, c);
  gfx->drawFastHLine(x, y, w, ((c >> 1) & 0x7BEF) + 0x7BEF);  // a lighter top edge (half way to white)
}

void stDrawAll() {
  gfx->fillRect(0, ST_TOP, SCREEN_WIDTH, 170 - ST_TOP, B_BG);
  for (int row = stShift(); row < stHeight; row++)
    stDrawBlock(row, stX[row % ST_KEEP], stW[row % ST_KEEP], stColour(row));
  stDrawBlock(stHeight, (int)stPos, stWidth, stColour(stHeight));
  gameHeaderRight(String(stScore()));
  showScreen();
}

void stNewRow() {
  stWidth = stW[(stHeight - 1) % ST_KEEP];
  float speed = min(380.0, 110.0 + 7.0 * stScore());
  bool fromLeft = stHeight % 2;
  stPos = fromLeft ? 0 : SCREEN_WIDTH - stWidth;
  stSpeed = fromLeft ? speed : -speed;
}

void stackStart() {
  stHeight = 1;
  stW[0] = 120;
  stX[0] = (SCREEN_WIDTH - 120) / 2;
  gfx->fillScreen(B_BG);
  gameHeader("Stack");
  stNewRow();
  stDrawAll();
  stFrameUs = micros();
}

void stackTick(unsigned long now) {
  if (now - gamePressAt > GAME_IDLE_MS) { gameOver(stScore(), String(stScore()), "Gone quiet..."); return; }
  unsigned long us = micros();
  if (us - stFrameUs < 15000) return;  // about 60 frames a second at most
  float dt = min(0.05f, (us - stFrameUs) / 1e6f);
  stFrameUs = us;
  stPos += stSpeed * dt;
  if (stPos < 0) { stPos = -stPos; stSpeed = -stSpeed; }
  int far = SCREEN_WIDTH - stWidth;
  if (stPos > far) { stPos = 2 * far - stPos; stSpeed = -stSpeed; }
  int y = stY(stHeight);
  gfx->fillRect(0, y, SCREEN_WIDTH, ST_BH, B_BG);
  stDrawBlock(stHeight, (int)stPos, stWidth, stColour(stHeight));
  gameFlushRows(y, ST_BH);
}

String stWord(int score) {
  if (score >= 40) return "Skyscraper!";
  if (score >= 25) return "Tower block";
  if (score >= 15) return "Nice and tall";
  if (score >= 8) return "Getting there";
  return "A small shed";
}

void stackPress(unsigned long pressUs) {
  int below = (stHeight - 1) % ST_KEEP, bx = stX[below], bw = stW[below];
  int x = (int)stPos, w = stWidth;
  if (abs(x - bx) <= ST_PERFECT) x = bx;  // perfect: nothing cut
  int left = max(x, bx), right = min(x + w, bx + bw);
  if (right - left <= 0) {  // missed the tower
    int y = stY(stHeight);
    gfx->fillRect(0, y, SCREEN_WIDTH, ST_BH, B_BG);
    stDrawBlock(stHeight, x, w, gfx->color565(220, 40, 40));
    gameFlushRows(y, ST_BH);
    gameLed(255, 0, 0);
    delay(900);
    gameOver(stScore(), String(stScore()), stWord(stScore()));
    return;
  }
  bool perfect = x == bx;
  stX[stHeight % ST_KEEP] = left;
  stW[stHeight % ST_KEEP] = right - left;
  stHeight++;
  if (perfect) gameLed(255, 255, 255);
  else gameLed(0, 0, 0);
  stNewRow();
  stDrawAll();
}
