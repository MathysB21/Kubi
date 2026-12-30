#pragma once
#include <Arduino.h>
#include <TFT_eSPI.h>
#include "MazeBoards.h"

// Tilt maze, played with the cube on its back, screen to the sky (MODE_MAZE).
// It is drawn the way the last upright face was (setViewFace), so it reads
// right for whoever tipped the cube back. In portrait views the 20x14 board is
// shown transposed (14 wide, 20 tall) so it fills the screen; steering follows
// what is on screen either way.
// Positions are in cell units (1.0 = one board cell), so the physics does not
// care how big the screen or the cells are.
// While the maze is being played the face is locked (see FACE_SETTLE_LOCKED).
// Without clear tilt input for this long the lock lets go, so a cube left on
// the maze face can never be stuck there.
#define MAZE_IDLE_UNLOCK_MS 45000

enum MazeState : uint8_t {
    MAZE_READY = 0,   // ball on S, timer waits for the first deliberate tilt
    MAZE_RUNNING,     // timer running
    MAZE_FALLING,     // dropping into a hole; respawns on S, timer keeps running
    MAZE_WON          // at the goal: time + best shown, then the next board
};

class MazeGame {
public:
    MazeGame();

    // The upright face (0..3) whose screen rotation the maze is drawn in.
    // Call before begin() when entering the maze.
    void setViewFace(int face);

    // Entering the maze face: (re)load the current board with the ball on S.
    void begin();
    void loadBoard(int index);

    // Load the best times (NVS mzt<n>, 100 boards each, tenths of a second in
    // 16 bits). Converts the older one-key-per-board times once, and when the
    // firmware brought new boards moves on to the first unsolved one. Call it
    // in setup(); anything that needs the times calls it as well.
    static void loadProgress();
    // Back to board 1 with every best time forgotten. Trophies and the gold
    // skin stay: they were earned. Hardware loop only; reloads the board if the
    // maze is up.
    // toBoard (0-based) > 0 instead undoes what someone else played: the times
    // before that board stay, the rest go, and so do the trophies earned past it.
    void resetProgress(bool mazeUp, int toBoard = 0);
    // The saved board index (0-based), how many boards have a best time, and
    // the most that ever had one (what the trophies go by). Any task may call it.
    static void readProgress(int& current, int& solved, int& top);

    // The gold skin: every board in gold. Only once all boards were solved.
    static bool goldUnlocked();
    static bool goldOn();
    static void setGold(bool on);   // any task; saved in NVS "goldSkin"

    // Feed the raw accelerometer (m/s^2) every loop iteration while the maze
    // face is up. Steering is real gravity: the reading's distance from the
    // level reading (SCREEN_UP_LEVEL_* in FaceMap.h), so level holds the ball
    // still. Nothing is captured at board start: the maze appears while the
    // cube is still being tipped back, and a snapshot then made a level cube
    // read as tilted. Instead a new board waits (ball on S, no physics) until
    // the cube has been still for ARM_MS, i.e. put down.
    void update(float ax, float ay, float az, uint32_t nowMs);

    // full = the screen was just cleared. Otherwise only the ball (and HUD
    // text that changed) is repainted.
    void draw(TFT_eSPI& tft, bool full, uint32_t nowMs);

    // True while someone is actively playing: clear tilt within MAZE_IDLE_UNLOCK_MS.
    bool isPlaying(uint32_t nowMs) const {
        return _lastInputMs != 0 && nowMs - _lastInputMs < MAZE_IDLE_UNLOCK_MS;
    }

    MazeState state() const { return _state; }
    uint32_t elapsedMs(uint32_t nowMs) const;
    uint32_t bestMs() const { return _best; }       // 0 = no best yet
    void placeBall(float x, float y) { _bx = x; _by = y; }
    int  boardIndex() const { return _board; }
    float ballX() const { return _bx; }
    float ballY() const { return _by; }

private:
    int  _board;
    int  _viewFace;                // FaceMap face whose rotation draws the maze
    bool _transposed;              // portrait view: board column c is screen row c
    char _cells[MAZE_ROWS][MAZE_COLS];
    float _startX, _startY;
    float _bx, _by;                // ball centre, cell units
    float _vx, _vy;                // cells/s

    // Input: low-passed accelerometer; arming waits for the cube to be put down
    float _fx, _fy, _fz;
    bool  _haveFilter;
    bool  _armed;                  // false: a new board waits for stillness
    float _armX, _armY, _armZ;     // reading the stillness is measured against
    uint32_t _armSince;
    uint32_t _lastUpdateMs;
    float _stepAccum;
    uint32_t _lastInputMs;         // 0 = no input since the board started

    // Game state
    MazeState _state;
    uint32_t _stateSince;
    uint32_t _runStart;
    uint32_t _finishMs;
    uint32_t _best;
    bool     _newBest;
    int      _trophy;              // MAZE_TROPHIES index just earned, -1 = none
    bool     _drawnGold;           // skin the board was last painted in
    float    _ballScale;           // 1 = normal, shrinks while falling

    void step(float dt, float tiltX, float tiltY);
    void collide();
    void checkCells(uint32_t nowMs);
    void setState(MazeState s, uint32_t nowMs) { _state = s; _stateSince = nowMs; }

    // Renderer state (valid while the scene is unchanged)
    int _cell, _ox, _oy;           // cell size and board origin in px
    int _drawnBallX, _drawnBallY;  // px, -1 = not drawn
    int _drawnBallR;
    int _drawnTenths;
    MazeState _drawnState;
    bool _needFull;                // board changed: repaint everything

    char cellAt(int c, int r) const;
    const struct MazeTheme& theme() const;
    int  screenCols() const { return _transposed ? MAZE_ROWS : MAZE_COLS; }
    int  screenRows() const { return _transposed ? MAZE_COLS : MAZE_ROWS; }
    void layout(TFT_eSPI& tft);
    void drawCell(TFT_eSPI& tft, int c, int r);
    void drawBall(TFT_eSPI& tft, int px, int py, int r);
    void restoreUnder(TFT_eSPI& tft, int px, int py, int r);
    void drawHud(TFT_eSPI& tft, bool full, uint32_t nowMs);
    void drawWinBanner(TFT_eSPI& tft);
};

extern MazeGame maze;
