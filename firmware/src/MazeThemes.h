#pragma once
// Maze colours and trophies. Every hundred boards the maze changes clothes, so
// a long run keeps feeling new; the last board, and every board once the gold
// skin is on, is gold. Checked by tools/maze_forge.py --themes: the ball, the
// holes' rims and the walls must all stand out from the floor.
#include <stdint.h>

#define RGB16(r, g, b) (uint16_t)((((r) & 0xF8) << 8) | (((g) & 0xFC) << 3) | ((b) >> 3))

struct MazeTheme {
    const char* name;
    uint16_t floor, wall, light, shadow;   // light/shadow: the walls' bevel
    uint16_t rim;                          // ring round a hole; the hole is black
    uint16_t goalA, goalB;
    uint16_t ball, ballShade;
    uint16_t accent;                       // the clock in the HUD
};

static const MazeTheme MAZE_THEMES[] = {
    // Boards 1-100: the wood of the cube itself
    { "Workshop",   0x0861, 0x8AC5, 0xC408, 0x59C3, 0x6B4D, 0xFEA0, 0x8400, 0xE71C, 0x9CD3, 0xFEA0 },
    { "Hedgerow",   RGB16(18, 13, 8),   RGB16(44, 116, 50),   RGB16(96, 180, 88),   RGB16(18, 62, 26),   RGB16(140, 112, 78),  RGB16(255, 214, 0), RGB16(132, 100, 0), RGB16(255, 112, 96),  RGB16(170, 52, 44),   RGB16(140, 220, 120) },
    { "Deep Freeze",RGB16(8, 14, 30),   RGB16(84, 146, 196),  RGB16(178, 224, 248), RGB16(38, 78, 120),  RGB16(110, 126, 160), RGB16(255, 214, 0), RGB16(132, 100, 0), RGB16(255, 172, 72),  RGB16(180, 104, 24),  RGB16(150, 215, 255) },
    { "Magma",      RGB16(20, 9, 9),    RGB16(132, 34, 22),   RGB16(240, 104, 32),  RGB16(66, 12, 10),   RGB16(150, 104, 88),  RGB16(255, 214, 0), RGB16(140, 92, 0),  RGB16(255, 246, 214), RGB16(196, 170, 120), RGB16(255, 140, 50) },
    { "Sweet Shop", RGB16(34, 14, 36),  RGB16(214, 88, 148),  RGB16(255, 176, 210), RGB16(128, 38, 88),  RGB16(156, 112, 170), RGB16(255, 224, 80),RGB16(150, 104, 20),RGB16(150, 255, 210), RGB16(70, 170, 130),  RGB16(255, 160, 205) },
    { "Blueprint",  RGB16(6, 14, 44),   RGB16(36, 80, 180),   RGB16(130, 178, 255), RGB16(16, 38, 96),   RGB16(116, 138, 190), RGB16(255, 214, 0), RGB16(132, 100, 0), RGB16(255, 255, 255), RGB16(168, 184, 220), RGB16(150, 190, 255) },
    { "Sandstorm",  RGB16(30, 20, 11),  RGB16(192, 154, 88),  RGB16(240, 212, 148), RGB16(118, 88, 42),  RGB16(136, 108, 74),  RGB16(255, 80, 60), RGB16(120, 24, 16), RGB16(96, 232, 232),  RGB16(30, 146, 150),  RGB16(240, 205, 130) },
    { "Arcade",     RGB16(10, 5, 22),   RGB16(108, 42, 190),  RGB16(190, 116, 255), RGB16(54, 16, 100),  RGB16(0, 150, 160),   RGB16(255, 224, 0), RGB16(140, 104, 0), RGB16(180, 255, 70),  RGB16(96, 166, 20),   RGB16(60, 230, 230) },
    { "Circuitry",  RGB16(6, 18, 16),   RGB16(12, 104, 86),   RGB16(48, 196, 156),  RGB16(4, 48, 42),    RGB16(184, 124, 60),  RGB16(255, 224, 80),RGB16(140, 100, 20),RGB16(255, 196, 150), RGB16(186, 110, 64),  RGB16(230, 160, 90) },
    { "Midnight",   RGB16(5, 5, 13),    RGB16(72, 76, 108),   RGB16(146, 152, 192), RGB16(34, 36, 56),   RGB16(104, 108, 146), RGB16(255, 214, 0), RGB16(120, 92, 0),  RGB16(255, 242, 170), RGB16(190, 168, 90),  RGB16(180, 188, 235) },
};
static const int MAZE_THEME_COUNT = sizeof(MAZE_THEMES) / sizeof(MAZE_THEMES[0]);
static const int MAZE_THEME_BOARDS = 100;  // boards per theme

// The reward. The goal is silver here, or it would vanish into the walls.
static const MazeTheme MAZE_GOLD =
    { "Solid Gold", RGB16(20, 13, 3),   RGB16(204, 152, 22),  RGB16(255, 232, 128), RGB16(122, 82, 6),   RGB16(150, 122, 64),  RGB16(255, 255, 255), RGB16(110, 130, 160), RGB16(255, 250, 228), RGB16(206, 170, 88), RGB16(255, 220, 90) };

// Trophies: how many boards must have a best time. The last is all of them.
// The app has the same list (dashboard/src/lib/trophies.ts).
struct MazeTrophy { int boards; const char* name; };
static const MazeTrophy MAZE_TROPHIES[] = {
    { 50,  "Bronze Marble" }, { 100, "Silver Marble" }, { 250, "Steel Nerves" },
    { 500, "Halfway Hero" },  { 750, "Maze Master" },   { 1000, "The Golden Kubi" },
};
static const int MAZE_TROPHY_COUNT = sizeof(MAZE_TROPHIES) / sizeof(MAZE_TROPHIES[0]);
