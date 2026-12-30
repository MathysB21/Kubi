#include "MazeGame.h"
#include "FaceMap.h"
#include "MazeThemes.h"
#include "AudioManager.h"
#include <Preferences.h>
#include <string.h>
#include <math.h>

MazeGame maze;

// The board's colours are its theme's (MazeThemes.h); these never change
static const uint16_t COL_HOLE        = 0x0000;
static const uint16_t COL_HUD         = 0x7BEF;
static const uint16_t COL_GOLD        = 0xFEA0;

static const int   HUD_H = 16;
static const float BALL_RADIUS = 0.32f;  // cell units

// --- Physics tuning (cell units; one cell is 16 px in landscape) ---
static const float STEP_S       = 0.005f; // fixed 200 Hz step
static const float MAX_FRAME_S  = 0.1f;   // drop time beyond this (stalls, face switch)
static const float GAIN         = 3.2f;   // cells/s^2 per m/s^2 of tilt (10 deg ~ 5.4 c/s^2)
static const float DEADZONE     = 0.35f;  // m/s^2 (~2 deg): sensor noise must not drift the ball
static const float DAMPING      = 1.1f;   // 1/s rolling drag
static const float MAX_SPEED    = 9.0f;   // cells/s; 0.045 cells per step << radius, no tunnelling
static const float RESTITUTION  = 0.35f;  // wall bounce
static const float FILTER_ALPHA = 0.35f;  // accelerometer low-pass per sample
static const uint32_t ARM_MS       = 400;   // still this long after entering the maze: put down
static const float    ARM_STILL    = 0.6f;  // m/s^2 of drift that still counts as still (a hand on it)

// --- Game rules ---
static const float    HOLE_CAPTURE = 0.30f;  // centre this close to a hole centre -> falls in
static const float    GOAL_CAPTURE = 0.40f;
static const uint32_t FALL_MS      = 500;    // shrink animation, then back to S
static const uint32_t WON_MS       = 3000;   // time/best banner before the next board
static const uint32_t TROPHY_MS    = 7000;   // a trophy deserves a longer look
static const uint32_t MAX_TIME_MS  = 999900; // HUD shows at most 999.9 s

// --- Best times ---
// Tenths of a second per board, 0 = not solved. In NVS as one blob per hundred
// boards: a new best rewrites 200 bytes, and 1,000 boards fit the 20 KB
// partition, which a key per board (mzb<n>, before 2026-12-29) would not.
static const int MAZE_MAX_BOARDS = 1000;
static const int TIMES_PER_KEY   = 100;
static uint16_t s_times[MAZE_MAX_BOARDS];
static bool s_loaded = false;
static volatile int  s_current = 0, s_solved = 0, s_top = 0; // read by the web task
static volatile bool s_gold = false;

static int boardCount() { return MAZE_BOARD_COUNT < MAZE_MAX_BOARDS ? MAZE_BOARD_COUNT : MAZE_MAX_BOARDS; }

static void saveTimes(Preferences& prefs, int board) {
    char key[8];
    int k = board / TIMES_PER_KEY;
    snprintf(key, sizeof(key), "mzt%d", k);
    prefs.putBytes(key, &s_times[k * TIMES_PER_KEY], TIMES_PER_KEY * sizeof(uint16_t));
}

static void countSolved() {
    int n = 0;
    for (int i = 0; i < boardCount(); i++) if (s_times[i]) n++;
    s_solved = n;
}

MazeGame::MazeGame()
    : _board(0), _viewFace(3), _transposed(false), _startX(1.5f), _startY(1.5f), _bx(1.5f), _by(1.5f),
      _vx(0), _vy(0), _fx(0), _fy(0), _fz(0),
      _haveFilter(false), _armed(false), _armX(0), _armY(0), _armZ(0), _armSince(0),
      _lastUpdateMs(0), _stepAccum(0), _lastInputMs(0),
      _state(MAZE_READY), _stateSince(0), _runStart(0), _finishMs(0), _best(0), _newBest(false), _trophy(-1), _drawnGold(false), _ballScale(1.0f),
      _cell(16), _ox(0), _oy(HUD_H), _drawnBallX(-1), _drawnBallY(-1), _drawnBallR(0),
      _drawnTenths(-1), _drawnState(MAZE_READY), _needFull(true) {
    memset(_cells, '#', sizeof(_cells));
}

void MazeGame::setViewFace(int face) {
    if (face < 0 || face >= FACE_COUNT) face = 0;
    bool transposed = (FACE_POSES[face].rotation % 2) == 0;  // portrait rotations 0 and 2
    if (face != _viewFace || transposed != _transposed) _needFull = true;
    _viewFace = face;
    _transposed = transposed;
}

void MazeGame::loadProgress() {
    if (s_loaded) return;
    s_loaded = true;
    char key[8];
    Preferences prefs;
    prefs.begin("kubi_settings", false);
    for (int k = 0; k * TIMES_PER_KEY < boardCount(); k++) {
        snprintf(key, sizeof(key), "mzt%d", k);
        prefs.getBytes(key, &s_times[k * TIMES_PER_KEY], TIMES_PER_KEY * sizeof(uint16_t));
    }
    // Once: the old keys, "mzb<n>" in milliseconds for the first fifty boards.
    // They are only removed after the new blob reads back right.
    if (prefs.getInt("mzVer", 1) < 2) {
        const int OLD_BOARDS = 50;
        for (int i = 0; i < OLD_BOARDS && i < boardCount(); i++) {
            snprintf(key, sizeof(key), "mzb%d", i);
            int ms = prefs.getInt(key, 0);
            if (ms > 0 && s_times[i] == 0) s_times[i] = ms < 100 ? 1 : (uint16_t)((ms > (int)MAX_TIME_MS ? (int)MAX_TIME_MS : ms) / 100);
        }
        saveTimes(prefs, 0);
        uint16_t check[TIMES_PER_KEY] = {};
        prefs.getBytes("mzt0", check, sizeof(check));
        if (memcmp(check, s_times, sizeof(check)) == 0) {
            for (int i = 0; i < OLD_BOARDS; i++) {
                snprintf(key, sizeof(key), "mzb%d", i);
                if (prefs.getInt(key, 0) != 0) prefs.remove(key);
            }
            prefs.putInt("mzVer", 2);
        }
    }
    countSolved();
    s_current = prefs.getInt("mzCur", 0);
    // New boards since last time: on to the first one without a best time
    if (prefs.getInt("mzN", 50) != boardCount()) {
        for (int i = 0; i < boardCount(); i++) {
            if (s_times[i] == 0) { s_current = i; prefs.putInt("mzCur", i); break; }
        }
        prefs.putInt("mzN", boardCount());
    }
    if (s_current < 0 || s_current >= boardCount()) s_current = 0;
    s_top = prefs.getInt("mzTop", 0);
    if (s_solved > s_top) { s_top = s_solved; prefs.putInt("mzTop", s_top); }
    s_gold = goldUnlocked() && prefs.getBool("goldSkin", false);
    prefs.end();
}

bool MazeGame::goldUnlocked() { return s_top >= MAZE_TROPHIES[MAZE_TROPHY_COUNT - 1].boards; }
bool MazeGame::goldOn() { return s_gold; }
void MazeGame::setGold(bool on) {
    on = on && goldUnlocked();
    s_gold = on;
    Preferences prefs;
    prefs.begin("kubi_settings", false);
    prefs.putBool("goldSkin", on);
    prefs.end();
}

const MazeTheme& MazeGame::theme() const {
    if (s_gold || _board == MAZE_TROPHIES[MAZE_TROPHY_COUNT - 1].boards - 1) return MAZE_GOLD;
    return MAZE_THEMES[(_board / MAZE_THEME_BOARDS) % MAZE_THEME_COUNT];
}

void MazeGame::begin() {
    loadProgress();
    loadBoard(s_current);
    // Just tipped onto its back: wait until it is put down before rolling.
    // (The next board after a win does not wait; the player is mid-game.)
    _armed = false;
    _armSince = 0;
}

void MazeGame::loadBoard(int index) {
    loadProgress();
    // Skip invalid boards rather than trap the ball in one
    for (int tries = 0; tries < boardCount(); tries++) {
        int i = ((index + tries) % boardCount() + boardCount()) % boardCount();
        if (mazeBoardValid(MazeBoardView(i).board())) {
            _board = i;
            break;
        }
    }
    MazeBoardView view(_board);
    const MazeBoard& b = view.board();
    for (int r = 0; r < MAZE_ROWS; r++) {
        memcpy(_cells[r], b.rows[r], MAZE_COLS);
        for (int c = 0; c < MAZE_COLS; c++) {
            if (_cells[r][c] == 'S') {
                _startX = c + 0.5f;
                _startY = r + 0.5f;
            }
        }
    }
    _bx = _startX;
    _by = _startY;
    _vx = _vy = 0;
    _ballScale = 1.0f;
    _lastInputMs = 0;
    _state = MAZE_READY;
    _stateSince = 0;
    _runStart = 0;
    _finishMs = 0;
    _newBest = false;
    _trophy = -1;
    _needFull = true;

    // Best time for this board, and remember where we are
    _best = s_times[_board] * 100UL;
    if (s_current != _board) {
        s_current = _board;
        Preferences prefs;
        prefs.begin("kubi_settings", false);
        prefs.putInt("mzCur", _board);
        prefs.end();
    }
}

void MazeGame::resetProgress(bool mazeUp, int toBoard) {
    loadProgress();
    if (toBoard < 0 || toBoard >= boardCount()) return;
    memset(&s_times[toBoard], 0, sizeof(s_times) - toBoard * sizeof(s_times[0]));
    Preferences prefs;
    prefs.begin("kubi_settings", false);
    for (int i = 0; i < boardCount(); i += TIMES_PER_KEY) saveTimes(prefs, i);
    prefs.putInt("mzCur", toBoard);
    if (toBoard > 0 && s_top > toBoard) { // or the next trophies would never show
        s_top = toBoard;
        prefs.putInt("mzTop", s_top);
        prefs.putBool("goldSkin", false);
        s_gold = false;
    }
    prefs.end();
    s_current = toBoard;
    countSolved();
    if (mazeUp) loadBoard(toBoard);
    else { _board = toBoard; _best = 0; }
}

void MazeGame::readProgress(int& current, int& solved, int& top) {
    current = s_current;
    solved = s_solved;
    top = s_top;
}

uint32_t MazeGame::elapsedMs(uint32_t nowMs) const {
    uint32_t t = 0;
    if (_state == MAZE_WON) t = _finishMs;
    else if (_state != MAZE_READY) t = nowMs - _runStart;
    return t > MAX_TIME_MS ? MAX_TIME_MS : t;
}

void MazeGame::update(float ax, float ay, float az, uint32_t nowMs) {
    if (!_haveFilter) {
        _fx = ax; _fy = ay; _fz = az;
        _haveFilter = true;
    } else {
        _fx += FILTER_ALPHA * (ax - _fx);
        _fy += FILTER_ALPHA * (ay - _fy);
        _fz += FILTER_ALPHA * (az - _fz);
    }

    if (!_armed) {
        float dx = _fx - _armX, dy = _fy - _armY, dz = _fz - _armZ;
        if (_armSince == 0 || dx * dx + dy * dy + dz * dz > ARM_STILL * ARM_STILL) {
            _armX = _fx; _armY = _fy; _armZ = _fz;   // still moving: start over
            _armSince = nowMs ? nowMs : 1;
        } else if (nowMs - _armSince >= ARM_MS) {
            _armed = true;
            _lastUpdateMs = nowMs;
            _stepAccum = 0;
        }
        if (!_armed) return;
    }

    // Timed states: the ball does not roll
    if (_state == MAZE_FALLING) {
        _ballScale = 1.0f - (float)(nowMs - _stateSince) / FALL_MS;
        if (nowMs - _stateSince >= FALL_MS) {
            _bx = _startX;
            _by = _startY;
            _vx = _vy = 0;
            _ballScale = 1.0f;
            setState(MAZE_RUNNING, nowMs);  // the clock kept running: that is the penalty
        }
        _lastUpdateMs = nowMs;
        return;
    }
    if (_state == MAZE_WON) {
        if (nowMs - _stateSince >= (_trophy >= 0 ? TROPHY_MS : WON_MS)) {
            loadBoard(_board + 1);
            _lastInputMs = nowMs; // still playing: keep the face lock through the board change
        }
        _lastUpdateMs = nowMs;
        return;
    }

    // Tilt from level, projected onto the screen axes of the view face
    // (FaceMap.h, shared with the sim's tilt injection). The cube lies on its
    // back, so the screen's top and right edges are what tip. Only the
    // in-screen components count, so the Z offset does not matter.
    KVec3 up, right, out;
    screenFrame(_viewFace, up, right, out);
    KVec3 d = { _fx - SCREEN_UP_LEVEL_X, _fy - SCREEN_UP_LEVEL_Y, 0 };
    float sx = -kDot(d, right);  // right edge down -> ball rolls right
    float sy =  kDot(d, up);     // top edge down   -> ball rolls up (screen y is down)
    // Screen axes to board axes: transposed, screen x is the board's row
    float tiltX = _transposed ? sy : sx;
    float tiltY = _transposed ? sx : sy;

    float mag = sqrtf(tiltX * tiltX + tiltY * tiltY);
    if (mag < DEADZONE) {
        tiltX = tiltY = 0;
    } else {
        float k = (mag - DEADZONE) / mag;  // continuous past the deadzone
        tiltX *= k;
        tiltY *= k;
        if (mag > DEADZONE * 1.5f) {
            _lastInputMs = nowMs ? nowMs : 1; // deliberate tilt: playing
            if (_state == MAZE_READY) {
                _runStart = nowMs;
                setState(MAZE_RUNNING, nowMs);
            }
        }
    }

    float dt = (nowMs - _lastUpdateMs) / 1000.0f;
    _lastUpdateMs = nowMs;
    if (dt > MAX_FRAME_S) dt = MAX_FRAME_S;
    _stepAccum += dt;
    while (_stepAccum >= STEP_S && (_state == MAZE_READY || _state == MAZE_RUNNING)) {
        step(STEP_S, tiltX, tiltY);
        checkCells(nowMs);
        _stepAccum -= STEP_S;
    }
}

void MazeGame::step(float dt, float tiltX, float tiltY) {
    _vx += (GAIN * tiltX - DAMPING * _vx) * dt;
    _vy += (GAIN * tiltY - DAMPING * _vy) * dt;
    float sp = sqrtf(_vx * _vx + _vy * _vy);
    if (sp > MAX_SPEED) {
        _vx *= MAX_SPEED / sp;
        _vy *= MAX_SPEED / sp;
    }
    _bx += _vx * dt;
    _by += _vy * dt;
    collide();
}

// Holes and the goal, checked after every physics step
void MazeGame::checkCells(uint32_t nowMs) {
    int c = (int)floorf(_bx), r = (int)floorf(_by);
    char cell = cellAt(c, r);
    float dx = _bx - (c + 0.5f), dy = _by - (r + 0.5f);
    float dist = sqrtf(dx * dx + dy * dy);

    if (cell == 'O' && dist < HOLE_CAPTURE) {
        _bx = c + 0.5f;  // drop into the middle of the hole
        _by = r + 0.5f;
        _vx = _vy = 0;
        if (_state == MAZE_READY) _runStart = nowMs;
        setState(MAZE_FALLING, nowMs);
        audio.playChime(CHIME_SLAM_OUCH);
    } else if (cell == 'G' && dist < GOAL_CAPTURE) {
        _vx = _vy = 0;
        _finishMs = (_state == MAZE_READY) ? 0 : nowMs - _runStart;
        if (_finishMs > MAX_TIME_MS) _finishMs = MAX_TIME_MS;
        uint16_t tenths = _finishMs < 100 ? 1 : (uint16_t)(_finishMs / 100);
        _newBest = (s_times[_board] == 0 || tenths < s_times[_board]);
        _trophy = -1;
        if (_newBest) {
            s_times[_board] = tenths;
            _best = tenths * 100UL;
            Preferences prefs;
            prefs.begin("kubi_settings", false);
            saveTimes(prefs, _board);
            countSolved();
            if (s_solved > s_top) {
                s_top = s_solved;
                prefs.putInt("mzTop", s_top);
                for (int i = 0; i < MAZE_TROPHY_COUNT; i++)
                    if (s_top == MAZE_TROPHIES[i].boards) _trophy = i;
                if (_trophy == MAZE_TROPHY_COUNT - 1) { // every board: gold from here on
                    s_gold = true;
                    prefs.putBool("goldSkin", true);
                }
            }
            prefs.end();
        }
        setState(MAZE_WON, nowMs);
        audio.playChime(_newBest ? CHIME_POMODORO_LONG_BREAK : CHIME_POMODORO_DONE);
    }
}

// Circle vs. wall cells: push out along the contact normal and reflect the
// normal velocity. Corners resolve naturally, so the ball rolls off edges.
void MazeGame::collide() {
    for (int pass = 0; pass < 2; pass++) {
        int c0 = (int)floorf(_bx - BALL_RADIUS), c1 = (int)floorf(_bx + BALL_RADIUS);
        int r0 = (int)floorf(_by - BALL_RADIUS), r1 = (int)floorf(_by + BALL_RADIUS);
        for (int r = r0; r <= r1; r++) {
            for (int c = c0; c <= c1; c++) {
                if (cellAt(c, r) != '#') continue;
                float nx = _bx < c ? c : (_bx > c + 1 ? c + 1 : _bx);
                float ny = _by < r ? r : (_by > r + 1 ? r + 1 : _by);
                float dx = _bx - nx, dy = _by - ny;
                float dist2 = dx * dx + dy * dy;
                if (dist2 >= BALL_RADIUS * BALL_RADIUS) continue;
                float dist = sqrtf(dist2);
                float ux, uy;
                if (dist > 1e-5f) {
                    ux = dx / dist; uy = dy / dist;
                } else {
                    // Centre inside the wall (should not happen): leave via the nearest face
                    float l = _bx - c, rr = c + 1 - _bx, t = _by - r, b = r + 1 - _by;
                    float m = fminf(fminf(l, rr), fminf(t, b));
                    ux = (m == l) ? -1.f : (m == rr) ? 1.f : 0.f;
                    uy = (m == t) ? -1.f : (m == b) ? 1.f : 0.f;
                    dist = -m;
                }
                float push = BALL_RADIUS - dist;
                _bx += ux * push;
                _by += uy * push;
                float vn = _vx * ux + _vy * uy;
                if (vn < 0) {
                    _vx -= (1.0f + RESTITUTION) * vn * ux;
                    _vy -= (1.0f + RESTITUTION) * vn * uy;
                }
            }
        }
    }
    // Last line of defence: never leave the board
    if (_bx < 1 + BALL_RADIUS) _bx = 1 + BALL_RADIUS;
    if (_by < 1 + BALL_RADIUS) _by = 1 + BALL_RADIUS;
    if (_bx > MAZE_COLS - 1 - BALL_RADIUS) _bx = MAZE_COLS - 1 - BALL_RADIUS;
    if (_by > MAZE_ROWS - 1 - BALL_RADIUS) _by = MAZE_ROWS - 1 - BALL_RADIUS;
}

char MazeGame::cellAt(int c, int r) const {
    if (c < 0 || r < 0 || c >= MAZE_COLS || r >= MAZE_ROWS) return '#';
    return _cells[r][c];
}

void MazeGame::layout(TFT_eSPI& tft) {
    int w = tft.width();
    int h = tft.height();
    int cw = w / screenCols();
    int ch = (h - HUD_H) / screenRows();
    _cell = cw < ch ? cw : ch;
    _ox = (w - _cell * screenCols()) / 2;
    _oy = HUD_H + (h - HUD_H - _cell * screenRows()) / 2;
}

// Board cell (c, r); transposed views draw it at screen cell (r, c)
void MazeGame::drawCell(TFT_eSPI& tft, int c, int r) {
    if (c < 0 || r < 0 || c >= MAZE_COLS || r >= MAZE_ROWS) return;
    int x = _ox + (_transposed ? r : c) * _cell;
    int y = _oy + (_transposed ? c : r) * _cell;
    int s = _cell;
    const MazeTheme& th = theme();
    switch (cellAt(c, r)) {
        case '#':
            tft.fillRect(x, y, s, s, th.wall);
            tft.drawFastHLine(x, y, s, th.light);
            tft.drawFastVLine(x, y, s, th.light);
            tft.drawFastHLine(x, y + s - 1, s, th.shadow);
            tft.drawFastVLine(x + s - 1, y, s, th.shadow);
            break;
        case 'O':
            tft.fillRect(x, y, s, s, th.floor);
            tft.fillCircle(x + s / 2, y + s / 2, s * 2 / 5, th.rim);
            tft.fillCircle(x + s / 2, y + s / 2, s * 2 / 5 - 1, COL_HOLE);
            break;
        case 'G': {
            // 4x4 gold checker flag
            int q = s / 4;
            for (int j = 0; j < 4; j++)
                for (int i = 0; i < 4; i++)
                    tft.fillRect(x + i * q, y + j * q, q, q, ((i + j) & 1) ? th.goalB : th.goalA);
            break;
        }
        default:
            tft.fillRect(x, y, s, s, th.floor);
            break;
    }
}

void MazeGame::drawBall(TFT_eSPI& tft, int px, int py, int r) {
    if (r <= 0) return;
    tft.fillCircle(px, py, r, theme().ballShade);
    if (r > 1) tft.fillCircle(px - 1, py - 1, r - 1, theme().ball);
    if (r > 2) tft.drawPixel(px - r / 2, py - r / 2, TFT_WHITE);
}

// Repaint the board cells under a ball drawn at (px, py) with radius r
void MazeGame::restoreUnder(TFT_eSPI& tft, int px, int py, int r) {
    r += 1;
    // Screen cells under the ball, then back to board cells
    int c0 = (px - r - _ox) / _cell, c1 = (px + r - _ox) / _cell;
    int r0 = (py - r - _oy) / _cell, r1 = (py + r - _oy) / _cell;
    for (int rr = r0; rr <= r1; rr++)
        for (int cc = c0; cc <= c1; cc++) {
            if (_transposed) drawCell(tft, rr, cc);
            else drawCell(tft, cc, rr);
        }
}

void MazeGame::drawHud(TFT_eSPI& tft, bool full, uint32_t nowMs) {
    int w = tft.width();
    tft.setTextPadding(0);
    // Portrait is 240 px wide: no room for the board name, or for the best
    // time next to "tilt to start"
    if (full) {
        char buf[40];
        if (_transposed) snprintf(buf, sizeof(buf), "%d/%d", _board + 1, boardCount());
        else snprintf(buf, sizeof(buf), "%d  %s", _board + 1, MazeBoardView(_board).board().name);
        tft.setTextDatum(ML_DATUM);
        tft.setTextColor(COL_HUD, TFT_BLACK);
        tft.drawString(buf, _ox + 2, HUD_H / 2, 1);
    }

    // Right side: live time (tenths) and the board's best; repaint on change only
    int tenths = (int)(elapsedMs(nowMs) / 100);
    if (_state == MAZE_READY) tenths = -2;
    if (!full && tenths == _drawnTenths && _state == _drawnState) return;
    _drawnTenths = tenths;

    char right[40];
    char best[16];
    if (_best) snprintf(best, sizeof(best), "best %lu.%lus", (unsigned long)(_best / 1000), (unsigned long)((_best / 100) % 10));
    else snprintf(best, sizeof(best), "best --");
    if (_state == MAZE_READY && _transposed) snprintf(right, sizeof(right), "tilt to start");
    else if (_state == MAZE_READY) snprintf(right, sizeof(right), "tilt to start   %s", best);
    else snprintf(right, sizeof(right), "%d.%ds   %s", tenths / 10, tenths % 10, best);

    tft.setTextDatum(MR_DATUM);
    tft.setTextColor(_state == MAZE_READY ? COL_HUD : theme().accent, TFT_BLACK);
    tft.setTextPadding(w / 2);
    tft.drawString(right, w - _ox - 2, HUD_H / 2, 1);
    tft.setTextPadding(0);
}

void MazeGame::drawWinBanner(TFT_eSPI& tft) {
    int cx = tft.width() / 2;
    int cy = _oy + (_cell * screenRows()) / 2;
    if (_trophy >= 0) {
        // A cup, the trophy's name, and what it was for
        bool last = _trophy == MAZE_TROPHY_COUNT - 1;
        tft.fillRoundRect(cx - 104, cy - 74, 208, 148, 12, TFT_BLACK);
        tft.drawRoundRect(cx - 104, cy - 74, 208, 148, 12, COL_GOLD);
        tft.drawRoundRect(cx - 102, cy - 72, 204, 144, 10, COL_GOLD);
        tft.drawCircle(cx - 19, cy - 48, 9, COL_GOLD);
        tft.drawCircle(cx + 19, cy - 48, 9, COL_GOLD);
        tft.fillRect(cx - 18, cy - 62, 36, 20, COL_GOLD);
        tft.fillCircle(cx, cy - 42, 18, COL_GOLD);
        tft.fillRect(cx - 4, cy - 26, 8, 14, COL_GOLD);
        tft.fillRect(cx - 16, cy - 14, 32, 5, COL_GOLD);
        char line[40];
        tft.setTextDatum(MC_DATUM);
        tft.setTextColor(TFT_WHITE, TFT_BLACK);
        tft.drawString(last ? "YOU DID IT!" : "TROPHY!", cx, cy + 12, 4);
        tft.setTextColor(COL_GOLD, TFT_BLACK);
        tft.drawString(MAZE_TROPHIES[_trophy].name, cx, cy + 38, 2);
        tft.setTextColor(COL_HUD, TFT_BLACK);
        snprintf(line, sizeof(line), last ? "You beat all %d boards" : "%d boards solved", MAZE_TROPHIES[_trophy].boards);
        tft.drawString(line, cx, cy + 58, 1);
        return;
    }
    tft.fillRoundRect(cx - 90, cy - 36, 180, 72, 10, TFT_BLACK);
    tft.drawRoundRect(cx - 90, cy - 36, 180, 72, 10, COL_GOLD);
    char buf[24];
    snprintf(buf, sizeof(buf), "%lu.%lus", (unsigned long)(_finishMs / 1000), (unsigned long)((_finishMs / 100) % 10));
    tft.setTextDatum(MC_DATUM);
    tft.setTextColor(TFT_WHITE, TFT_BLACK);
    tft.drawString(buf, cx, cy - 10, 4);
    tft.setTextColor(_newBest ? COL_GOLD : COL_HUD, TFT_BLACK);
    tft.drawString(_newBest ? "NEW BEST!" : "Nice!", cx, cy + 20, 2);
}

void MazeGame::draw(TFT_eSPI& tft, bool full, uint32_t nowMs) {
    if (_drawnGold != s_gold) _needFull = true;   // skin switched in the app
    if (_needFull && !full) {
        tft.fillScreen(TFT_BLACK);  // new board: not steady state
        full = true;
    }
    if (full) {
        _needFull = false;
        _drawnGold = s_gold;
        layout(tft);
        for (int r = 0; r < MAZE_ROWS; r++)
            for (int c = 0; c < MAZE_COLS; c++)
                drawCell(tft, c, r);
        _drawnBallX = _drawnBallY = -1;
        _drawnTenths = -1;
    }

    // Only the ball moves: restore what it covered, then draw it again.
    // (It sits still while the win banner is up, so the banner stays intact.)
    float sx = _transposed ? _by : _bx;  // ball in screen cells
    float sy = _transposed ? _bx : _by;
    int px = _ox + (int)(sx * _cell + 0.5f);
    int py = _oy + (int)(sy * _cell + 0.5f);
    int r = (int)(BALL_RADIUS * _cell * (_ballScale > 0 ? _ballScale : 0) + 0.5f);
    if (px != _drawnBallX || py != _drawnBallY || r != _drawnBallR) {
        if (_drawnBallX >= 0) restoreUnder(tft, _drawnBallX, _drawnBallY, _drawnBallR);
        drawBall(tft, px, py, r);
        _drawnBallX = px;
        _drawnBallY = py;
        _drawnBallR = r;
    }
    if (_state == MAZE_WON && (full || _drawnState != MAZE_WON)) drawWinBanner(tft);

    drawHud(tft, full, nowMs);
    _drawnState = _state;
}
