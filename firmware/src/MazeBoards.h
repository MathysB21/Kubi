#pragma once

// Maze boards, MAZE_COLS x MAZE_ROWS. The first ones are hand-drawn ASCII
// (MAZE_BOARDS); the rest come from tools/maze_forge.py, packed (MazePack.cpp).
// Use MazeBoardView to read any board; both kinds look the same through it.
//   '#' wall   ' ' floor   'S' ball start (exactly one)
//   'G' goal (exactly one)   'O' hole (falls back to S)
// Corridors must be at least one cell wide; the ball is smaller than a cell.

#define MAZE_COLS 20
#define MAZE_ROWS 14

struct MazeBoard {
    const char* name;
    const char* rows[MAZE_ROWS];
};

extern const MazeBoard MAZE_BOARDS[];   // the hand-drawn ones only
extern const int MAZE_DRAWN_COUNT;
extern const int MAZE_BOARD_COUNT;      // all of them

// Board i (0-based) as a MazeBoard. A packed board is unpacked into the view,
// so the view must outlive the use of its board.
class MazeBoardView {
public:
    explicit MazeBoardView(int i);
    const MazeBoard& board() const { return _b; }
private:
    MazeBoardView(const MazeBoardView&) = delete;
    MazeBoardView& operator=(const MazeBoardView&) = delete;
    MazeBoard _b;
    char _text[MAZE_ROWS][MAZE_COLS + 1];
};

// True if the board has the right shape, exactly one S and one G, and a
// closed outer wall. Invalid boards are skipped rather than trapping the ball.
bool mazeBoardValid(const MazeBoard& b);
