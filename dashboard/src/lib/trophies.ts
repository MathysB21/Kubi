// Maze trophies. Same list as MAZE_TROPHIES in firmware/src/MazeThemes.h; the
// count that earns them is mazeTop from /api/state, which a maze reset keeps.
export interface Trophy {
  boards: number;
  name: string;
  color: string;
}

export const TROPHIES: Trophy[] = [
  { boards: 50, name: "Bronze Marble", color: "#cd7f32" },
  { boards: 100, name: "Silver Marble", color: "#cbd5e1" },
  { boards: 250, name: "Steel Nerves", color: "#7dd3fc" },
  { boards: 500, name: "Halfway Hero", color: "#a78bfa" },
  { boards: 750, name: "Maze Master", color: "#fb7185" },
  { boards: 1000, name: "The Golden Kubi", color: "#facc15" },
];
