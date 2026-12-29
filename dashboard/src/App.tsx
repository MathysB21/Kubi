import {
  Clock,
  Timer,
  Smile,
  Sparkles,
  Activity,
  RefreshCw,
  TriangleAlert,
  Wifi,
  Battery,
  Thermometer,
  BellRing,
  Play,
  Pause,
  SkipForward,
  RotateCcw,
  Sliders,
  Moon,
  MoonStar,
  WifiOff,
  Palette,
  Volume2,
  VolumeX,
  Sun,
  Flower2,
  Music,
  Coffee,
  Sunset,
  Laptop,
  Dumbbell,
  Gauge,
  BatteryCharging,
  BatteryFull,
  PlugZap,
  Image,
  Power,
  Gamepad2,
  Trophy,
} from "lucide-react";
import { Accordion } from "./components/Accordion";
import {
  useQuery,
  useMutation,
  useQueryClient,
  QueryClient,
  QueryClientProvider,
} from "@tanstack/react-query";
import { Toaster, toast } from "sonner";
import { useEffect, useState } from "react";
import { SpinningCube } from "./components/SpinningCube";
import { CreatorPanel } from "./components/CreatorPanel";
import { useSliderDraft } from "./lib/useSliderDraft";
import { TROPHIES } from "./lib/trophies";
import { Link } from "react-router";

// Detailed Pomodoro state
interface PomodoroState {
  phase: number;
  phaseName: string;
  remaining: number;
  total: number;
  isPaused: boolean;
  isStarted: boolean;
  hasChimed: boolean;
  cycle: number;
  cycleTarget: number;
  focusMin: number;
  shortBreakMin: number;
  longBreakMin: number;
  colorWork: string;
  colorShort: string;
  colorLong: string;
}

// Shape of Kubi API state
interface KubiState {
  mode: number;
  temp: number;
  battery: number;
  sleepTimeoutMin?: number;
  volume?: number; // chime volume, 0-100
  isSleeping?: boolean;
  batteryVoltage?: number;
  batteryState?: "draining" | "charging" | "full" | "disconnected" | "checking";
  batteryMinutes?: number; // to empty or to full, -1 = still estimating
  pressure?: number; // hPa
  chargeAlertHigh?: number; // 0 = off
  chargeAlertLow?: number; // 0 = off
  mascotScene?: number;
  mascotPreview?: boolean; // true while a scene picked here is showing
  mascotPreviewLeftMin?: number; // minutes left on that preview
  // Night mode (firmware NightMode.h); times are minutes after midnight
  nightOn?: boolean;
  nightFrom?: number;
  nightTo?: number;
  nightFaces?: number; // bit per face mode: 0 clock, 1 Pomodoro, 2 mascot, 3 ambient, 4 maze
  nightLevel?: number; // 1 (faintest) .. nightLevels
  nightLevels?: number;
  isNight?: boolean;
  nightPreview?: boolean;
  // Maze progress
  mazeBoard?: number; // 1-based board he is on
  mazeCount?: number;
  mazeSolved?: number; // boards with a best time
  mazeTop?: number; // most boards ever solved: trophies go by this, a reset keeps it
  goldUnlocked?: boolean;
  goldSkin?: boolean;
  pomodoro: PomodoroState;
  [key: string]: any;
}

const DEFAULT_STATE: KubiState = {
  mode: 0,
  temp: 22.0,
  battery: 100,
  pomodoro: {
    phase: 0,
    phaseName: "FOCUS",
    remaining: 25 * 60,
    total: 25 * 60,
    isPaused: false,
    isStarted: false,
    hasChimed: false,
    cycle: 0,
    cycleTarget: 4,
    focusMin: 25,
    shortBreakMin: 5,
    longBreakMin: 15,
    colorWork: "#F59E0B",
    colorShort: "#10B981",
    colorLong: "#0EA5E9",
  },
};

const FACE_MODES = [
  { id: 0, name: "Face 1: Focus Clock", desc: "Minimal digital & analog clock with date", icon: Clock },
  { id: 1, name: "Face 2: Pomodoro", desc: "Auto focus timer with 8-bit chimes", icon: Timer },
  { id: 2, name: "Face 3: Mascot & Temp", desc: "Kubi routine & room telemetry", icon: Smile },
  { id: 3, name: "Face 4: Ambient", desc: "Slow colour glow for a dark room", icon: Sparkles },
];
// Lying on its back, screen to the sky. Not in the selector: only lying
// Kubi down opens it.
const MAZE_MODE = { id: 4, name: "Screen up: Tilt Maze", desc: "Lay Kubi on his back and tilt", icon: Gamepad2 };

// Minutes of inactivity before the Mascot face turns its screen off (0 = never)
// The Mascot face's scenes, by firmware index. Birthday (1) and Christmas (2)
// are left out on purpose: they only turn up on their day.
const SCENES = [
  { id: 0, title: "Beach", icon: Sun },
  { id: 3, title: "Flower field", icon: Flower2 },
  { id: 4, title: "Music", icon: Music },
  { id: 5, title: "Cafe", icon: Coffee },
  { id: 6, title: "Bedtime", icon: Moon },
  { id: 7, title: "Sunset", icon: Sunset },
  { id: 8, title: "Working", icon: Laptop },
  { id: 9, title: "Gym", icon: Dumbbell },
];

function formatDuration(minutes: number): string {
  const h = Math.floor(minutes / 60);
  const m = minutes % 60;
  if (h === 0) return `${m} min`;
  return m === 0 ? `${h} h` : `${h} h ${m} min`;
}

// Night mode: which faces may stay on (bit = face mode id)
const NIGHT_FACE_OPTIONS = [
  { bit: 0, label: "Clock", icon: Clock },
  { bit: 1, label: "Pomodoro", icon: Timer },
  { bit: 2, label: "Kubi's World", icon: Smile },
  { bit: 3, label: "Glow", icon: Sparkles },
  { bit: 4, label: "Maze", icon: Gamepad2 },
];

// Minutes after midnight <-> "HH:MM" for <input type="time">
function minutesToTime(m: number): string {
  const h = Math.floor(m / 60) % 24;
  return `${String(h).padStart(2, "0")}:${String(m % 60).padStart(2, "0")}`;
}
function timeToMinutes(t: string): number | null {
  const match = /^(\d{1,2}):(\d{2})/.exec(t);
  if (!match) return null;
  const h = Number(match[1]);
  const m = Number(match[2]);
  return h < 24 && m < 60 ? h * 60 + m : null;
}

function batteryLine(d: { batteryState?: string; batteryMinutes?: number }): string {
  const mins = d.batteryMinutes ?? -1;
  if (d.batteryState === "disconnected") return "Battery cut off - plug in the USB-C charger";
  // After a restart Kubi watches the voltage trend for up to 30 min (no charger signal yet: Revision 2 notes)
  if (d.batteryState === "checking") return "Checking if I'm charging...";
  if (d.batteryState === "full") return "Full - you can unplug";
  if (d.batteryState === "charging") return mins >= 0 ? `Charging, full in ~${formatDuration(mins)}` : "Charging, estimating...";
  return mins >= 0 ? `~${formatDuration(mins)} left` : "On battery, estimating...";
}

const SLEEP_OPTIONS = [
  { min: 0, label: "Never" },
  { min: 1, label: "1 min" },
  { min: 2, label: "2 min" },
  { min: 5, label: "5 min" },
  { min: 10, label: "10 min" },
  { min: 15, label: "15 min" },
  { min: 30, label: "30 min" },
];

const PRESET_COLORS = [
  "#F59E0B", // Amber
  "#10B981", // Emerald
  "#0EA5E9", // Sky
  "#F43F5E", // Rose
  "#8B5CF6", // Violet
  "#06B6D4", // Cyan
  "#EAB308", // Yellow
  "#EC4899", // Pink
];

const queryClient = new QueryClient();

function formatTime(totalSecs: number) {
  const mins = Math.floor(totalSecs / 60);
  const secs = totalSecs % 60;
  return `${String(mins).padStart(2, "0")}:${String(secs).padStart(2, "0")}`;
}

function KubiDashboard() {
  const qc = useQueryClient();

  // 1. Fetch system state. Failures throw so the UI can show that Kubi is
  // unreachable instead of rendering plausible-looking defaults.
  const {
    data: liveData,
    isLoading,
    isError,
    dataUpdatedAt,
    refetch,
  } = useQuery<KubiState>({
    queryKey: ["kubiState"],
    queryFn: async () => {
      const res = await fetch("/api/state");
      if (!res.ok) throw new Error(`Kubi responded ${res.status}`);
      const json = await res.json();
      return {
        ...DEFAULT_STATE,
        ...json,
        pomodoro: {
          ...DEFAULT_STATE.pomodoro,
          ...(json.pomodoro || {}),
        },
      };
    },
    retry: 1,
    refetchInterval: 1000, // 1Hz live polling for smooth timer sync
  });
  // Only ever real data past the connection gate below
  const data = liveData ?? DEFAULT_STATE;
  const isStale = isError && liveData !== undefined;

  // Sliders: each shows the dragged value and sends one save when it goes
  // still or is let go (useSliderDraft). Volume plays a chime per save.
  const volumeSlider = useSliderDraft(data.volume ?? 25, (v) => mutation.mutate({ volume: v }));
  const volume = volumeSlider.value;
  const pomoNow = data.pomodoro || DEFAULT_STATE.pomodoro;
  const focusSlider = useSliderDraft(pomoNow.focusMin, (v) => mutation.mutate({ focusMin: v }));
  const shortSlider = useSliderDraft(pomoNow.shortBreakMin, (v) => mutation.mutate({ shortBreakMin: v }));
  const longSlider = useSliderDraft(pomoNow.longBreakMin, (v) => mutation.mutate({ longBreakMin: v }));
  const cyclesSlider = useSliderDraft(pomoNow.cycleTarget, (v) => mutation.mutate({ cycleTarget: v }));
  // Night brightness: Kubi previews a new level for 30 s so it can be judged
  const nightLevelSlider = useSliderDraft(data.nightLevel ?? 4, (v) => mutation.mutate({ nightLevel: v }));

  // Charge reminders: 0 = off. An off reminder's slider rests at a suggested
  // level and stays draggable: dragging it turns the reminder on.
  const ALERT_DEFAULT_HIGH = 80;
  const ALERT_DEFAULT_LOW = 20;
  const alertHighSlider = useSliderDraft(
    (data.chargeAlertHigh ?? 0) > 0 ? data.chargeAlertHigh! : ALERT_DEFAULT_HIGH,
    (v) => mutation.mutate({ chargeAlertHigh: v })
  );
  const alertLowSlider = useSliderDraft(
    (data.chargeAlertLow ?? 0) > 0 ? data.chargeAlertLow! : ALERT_DEFAULT_LOW,
    (v) => mutation.mutate({ chargeAlertLow: v })
  );

  // Creator panel (the brother's backdoor): five taps on the title within 3 s
  // open or hide it. Remembered in this browser only; storage can be blocked.
  const [creatorOpen, setCreatorOpen] = useState(() => {
    try {
      return localStorage.getItem("kubi.creator") === "1";
    } catch {
      return false;
    }
  });
  const [titleTaps, setTitleTaps] = useState<number[]>([]);
  const setCreator = (open: boolean) => {
    setCreatorOpen(open);
    try {
      if (open) localStorage.setItem("kubi.creator", "1");
      else localStorage.removeItem("kubi.creator");
    } catch {
      /* per-browser convenience only */
    }
  };
  const onTitleTap = () => {
    const now = Date.now();
    const taps = [...titleTaps.filter((t) => now - t < 3000), now];
    if (taps.length >= 5) {
      setTitleTaps([]);
      setCreator(!creatorOpen);
    } else {
      setTitleTaps(taps);
    }
  };

  // Nap: Kubi goes dark and offline until picked up. Two taps so it cannot happen by accident.
  const [napArmed, setNapArmed] = useState(false);
  useEffect(() => {
    if (!napArmed) return;
    const t = setTimeout(() => setNapArmed(false), 5000);
    return () => clearTimeout(t);
  }, [napArmed]);
  const napMutation = useMutation({
    mutationFn: async () => {
      const res = await fetch("/api/nap", { method: "POST" });
      if (!res.ok) throw new Error("Nap failed");
      return res.json();
    },
    onSuccess: () => {
      setNapArmed(false);
      toast.success("Good night, Kubi. Pick him up to wake him.", { duration: 8000 });
    },
    onError: () => toast.error("Could not reach Kubi"),
  });

  // 2. Settings mutation
  const mutation = useMutation({
    mutationFn: async (payload: Partial<KubiState> & Record<string, any>) => {
      const res = await fetch("/api/settings", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      if (!res.ok) throw new Error("Failed to update settings");
      return res.json();
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["kubiState"] });
      toast.success("Settings saved to Kubi");
    },
    onError: () => {
      toast.error("Could not communicate with Kubi");
    },
  });

  // 3. Direct Pomodoro actions mutation
  const pomodoroActionMutation = useMutation({
    mutationFn: async (action: "play" | "pause" | "toggle" | "skip" | "reset") => {
      const res = await fetch("/api/pomodoro/action", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ action }),
      });
      if (!res.ok) throw new Error("Action failed");
      return res.json();
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["kubiState"] });
    },
    onError: () => {
      toast.error("Pomodoro action failed");
    },
  });

  const activeFace = data.mode === MAZE_MODE.id ? MAZE_MODE : FACE_MODES[data.mode] || FACE_MODES[0];
  // 4. Factory reset (two-step: the button only arms the confirm panel)
  const [resetArmed, setResetArmed] = useState(false);
  const factoryResetMutation = useMutation({
    mutationFn: async () => {
      const res = await fetch("/api/factory-reset", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ confirm: "ERASE" }),
      });
      if (!res.ok) throw new Error("Reset refused");
      return res.json();
    },
    onSuccess: () => {
      setResetArmed(false);
      toast.success("Kubi is erasing everything and restarting. Join the Kubi-Setup WiFi to set it up again.", {
        duration: 15000,
      });
    },
    onError: () => {
      toast.error("Kubi did not accept the reset");
    },
  });

  // 5. Maze progress reset (two-step, like the factory reset)
  const [mazeResetArmed, setMazeResetArmed] = useState(false);
  const mazeResetMutation = useMutation({
    mutationFn: async () => {
      const res = await fetch("/api/maze/reset", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ confirm: true }),
      });
      if (!res.ok) throw new Error("Reset refused");
      return res.json();
    },
    onSuccess: () => {
      setMazeResetArmed(false);
      qc.invalidateQueries({ queryKey: ["kubiState"] });
      toast.success("Maze reset: back to board 1, best times cleared");
    },
    onError: () => toast.error("Kubi did not accept the reset"),
  });

  // Maze trophies, and the gold skin that comes with the last one. It dresses
  // the whole app through [data-skin="gold"] in index.css.
  const mazeTop = data.mazeTop ?? data.mazeSolved ?? 0;
  const nextTrophy = TROPHIES.find((t) => mazeTop < t.boards);
  const goldSkin = !!data.goldSkin;
  useEffect(() => {
    if (goldSkin) document.documentElement.dataset.skin = "gold";
    else delete document.documentElement.dataset.skin;
  }, [goldSkin]);

  const nightFaceMask = data.nightFaces ?? 1;
  const nightOn = data.nightOn ?? true;

  const pomo = data.pomodoro || DEFAULT_STATE.pomodoro;

  // Resolve current active color for Pomodoro
  let activePhaseColor = pomo.colorWork || "#F59E0B";
  if (pomo.phase === 1) activePhaseColor = pomo.colorShort || "#10B981";
  if (pomo.phase === 2) activePhaseColor = pomo.colorLong || "#0EA5E9";

  const accordionItems = [
    // POMODORO CONFIGURATION ITEM
    {
      headerContent: (
        <div className="flex items-center gap-3 font-medium text-zinc-100">
          <Sliders size={18} className="text-amber-500" /> Pomodoro Configuration
        </div>
      ),
      bodyContent: (
        <div className="space-y-5 text-sm">
          <p className="text-xs text-zinc-500 leading-relaxed">
            Customize phase durations, session targets, and the countdown text colors rendered on Kubi's display.
          </p>

          {/* DURATION SLIDERS */}
          <div className="space-y-4">
            <div className="space-y-1.5">
              <div className="flex justify-between text-xs">
                <span className="text-zinc-300 font-medium">Work / Focus Duration</span>
                <span className="font-mono text-amber-500">{focusSlider.value} mins</span>
              </div>
              <input
                type="range"
                min="1"
                max="90"
                {...focusSlider.input}
                className="kubi-range"
                style={{ "--range": "#f59e0b" } as React.CSSProperties}
              />
            </div>

            <div className="space-y-1.5">
              <div className="flex justify-between text-xs">
                <span className="text-zinc-300 font-medium">Short Break Duration</span>
                <span className="font-mono text-emerald-400">{shortSlider.value} mins</span>
              </div>
              <input
                type="range"
                min="1"
                max="30"
                {...shortSlider.input}
                className="kubi-range"
                style={{ "--range": "#10b981" } as React.CSSProperties}
              />
            </div>

            <div className="space-y-1.5">
              <div className="flex justify-between text-xs">
                <span className="text-zinc-300 font-medium">Long Break Duration</span>
                <span className="font-mono text-sky-400">{longSlider.value} mins</span>
              </div>
              <input
                type="range"
                min="5"
                max="60"
                {...longSlider.input}
                className="kubi-range"
                style={{ "--range": "#0ea5e9" } as React.CSSProperties}
              />
            </div>

            <div className="space-y-1.5">
              <div className="flex justify-between text-xs">
                <span className="text-zinc-300 font-medium">Sessions Before Long Break</span>
                <span className="font-mono text-zinc-300">{cyclesSlider.value} sessions</span>
              </div>
              <input
                type="range"
                min="2"
                max="8"
                {...cyclesSlider.input}
                className="kubi-range"
                style={{ "--range": "#a1a1aa" } as React.CSSProperties}
              />
            </div>
          </div>

          {/* COLOR PICKERS */}
          <div className="pt-4 border-t border-zinc-800/80 space-y-3">
            <div className="flex items-center gap-2 mb-1">
              <Palette size={14} className="text-amber-500" />
              <span className="text-xs font-semibold text-zinc-300 uppercase tracking-wider">
                Display Text Colors
              </span>
            </div>

            {/* Work Color */}
            <div className="space-y-1.5">
              <div className="flex justify-between text-xs items-center">
                <span className="text-zinc-400">Work Mode Text</span>
                <span className="w-3.5 h-3.5 rounded-full border border-zinc-700" style={{ backgroundColor: pomo.colorWork }} />
              </div>
              <div className="flex gap-2">
                {PRESET_COLORS.map((col) => (
                  <button
                    key={col}
                    onClick={() => mutation.mutate({ colorWork: col })}
                    className={`w-6 h-6 rounded-full border cursor-pointer transition-transform hover:scale-110 ${
                      pomo.colorWork === col ? "border-white ring-2 ring-white/40 scale-105" : "border-transparent"
                    }`}
                    style={{ backgroundColor: col }}
                  />
                ))}
              </div>
            </div>

            {/* Short Break Color */}
            <div className="space-y-1.5 pt-1">
              <div className="flex justify-between text-xs items-center">
                <span className="text-zinc-400">Short Break Text</span>
                <span className="w-3.5 h-3.5 rounded-full border border-zinc-700" style={{ backgroundColor: pomo.colorShort }} />
              </div>
              <div className="flex gap-2">
                {PRESET_COLORS.map((col) => (
                  <button
                    key={col}
                    onClick={() => mutation.mutate({ colorShort: col })}
                    className={`w-6 h-6 rounded-full border cursor-pointer transition-transform hover:scale-110 ${
                      pomo.colorShort === col ? "border-white ring-2 ring-white/40 scale-105" : "border-transparent"
                    }`}
                    style={{ backgroundColor: col }}
                  />
                ))}
              </div>
            </div>

            {/* Long Break Color */}
            <div className="space-y-1.5 pt-1">
              <div className="flex justify-between text-xs items-center">
                <span className="text-zinc-400">Long Break Text</span>
                <span className="w-3.5 h-3.5 rounded-full border border-zinc-700" style={{ backgroundColor: pomo.colorLong }} />
              </div>
              <div className="flex gap-2">
                {PRESET_COLORS.map((col) => (
                  <button
                    key={col}
                    onClick={() => mutation.mutate({ colorLong: col })}
                    className={`w-6 h-6 rounded-full border cursor-pointer transition-transform hover:scale-110 ${
                      pomo.colorLong === col ? "border-white ring-2 ring-white/40 scale-105" : "border-transparent"
                    }`}
                    style={{ backgroundColor: col }}
                  />
                ))}
              </div>
            </div>
          </div>
        </div>
      ),
    },
    // SCENES ITEM
    {
      headerContent: (
        <div className="flex items-center gap-3 font-medium text-zinc-100">
          <Image size={18} className="text-amber-500" /> Kubi's Scenes
        </div>
      ),
      bodyContent: (
        <div className="space-y-4 text-sm">
          <p className="text-xs text-zinc-500 leading-relaxed">
            Kubi picks his own scene on the Mascot face, by the time of day and the day of the week. Pick one here to
            peek at it for 10 minutes; then Kubi takes over again.
          </p>
          <div className="grid grid-cols-4 gap-2">
            {SCENES.map((scene) => {
              const Icon = scene.icon;
              const isActive = data.mascotScene === scene.id;
              return (
                <button
                  key={scene.id}
                  onClick={() => mutation.mutate({ mascotScene: scene.id })}
                  className={`flex flex-col items-center gap-1 py-2.5 rounded-xl text-xs font-medium border transition-colors cursor-pointer ${
                    isActive
                      ? "bg-amber-500/10 border-amber-500/50 text-amber-500"
                      : "bg-zinc-950 border-zinc-800 text-zinc-400 hover:text-zinc-200 hover:border-zinc-700"
                  }`}
                >
                  <Icon size={16} />
                  {scene.title}
                </button>
              );
            })}
          </div>
          <div className="flex items-center justify-between text-xs">
            <span className="text-zinc-500">
              {data.mascotPreview
                ? "Showing your pick for now."
                : SCENES.some((sc) => sc.id === data.mascotScene)
                  ? `Kubi's pick: ${SCENES.find((sc) => sc.id === data.mascotScene)?.title}.`
                  : "Kubi is up to something special today."}
            </span>
            {data.mascotPreview && (
              <button
                onClick={() => mutation.mutate({ mascotScene: -1 })}
                className="px-2.5 py-1 bg-zinc-800 hover:bg-zinc-700 text-zinc-300 rounded-lg transition-colors cursor-pointer"
              >
                Let Kubi choose
              </button>
            )}
          </div>
        </div>
      ),
    },
    // BATTERY REMINDERS ITEM
    {
      headerContent: (
        <div className="flex items-center gap-3 font-medium text-zinc-100">
          <PlugZap size={18} className="text-amber-500" /> Battery Reminders
        </div>
      ),
      bodyContent: (
        <div className="space-y-4 text-sm">
          <p className="text-xs text-zinc-500 leading-relaxed">
            Kubi chimes and shows a note when it is time to unplug or plug in (during the night hours, set under Night
            Mode, just the note, no chime). Tap Kubi to dismiss it. The charger itself always fills the battery; this only reminds you.
          </p>
          {[
            { label: "Remind me to unplug at", slider: alertHighSlider, saved: data.chargeAlertHigh ?? 0, min: 50, max: 100, key: "chargeAlertHigh" },
            { label: "Remind me to plug in at", slider: alertLowSlider, saved: data.chargeAlertLow ?? 0, min: 5, max: 50, key: "chargeAlertLow" },
          ].map((r) => {
            // Dragging an off reminder turns it on at the dragged level
            const on = r.saved > 0 || r.slider.drafting;
            return (
              <div key={r.key} className="space-y-1">
                <div className="flex justify-between items-center gap-3 text-xs">
                  <span className="text-zinc-300 font-medium">{r.label}</span>
                  <button
                    onClick={() => mutation.mutate({ [r.key]: on ? 0 : r.slider.value })}
                    className={`shrink-0 px-2.5 py-1 rounded-md font-mono cursor-pointer ${
                      on ? "bg-amber-500/10 text-amber-500" : "bg-zinc-800 text-zinc-500"
                    }`}
                    aria-label={on ? `${r.label}: turn off` : `${r.label}: turn on`}
                  >
                    {on ? `${r.slider.value}%` : "Off"}
                  </button>
                </div>
                <input
                  type="range"
                  min={r.min}
                  max={r.max}
                  step={1}
                  aria-label={r.label}
                  {...r.slider.input}
                  className={`kubi-range ${on ? "" : "opacity-40"}`}
                />
              </div>
            );
          })}
        </div>
      ),
    },
    // POWER ITEM
    {
      headerContent: (
        <div className="flex items-center gap-3 font-medium text-zinc-100">
          <Power size={18} className="text-amber-500" /> Power
        </div>
      ),
      bodyContent: (
        <div className="space-y-4 text-sm">
          <p className="text-xs text-zinc-500 leading-relaxed">
            Put Kubi to sleep when you are away: his screen, sound and WiFi switch off until someone picks him up.
            He still charges while asleep. A full battery lasts about a week this way; for longer, keep him plugged in.
          </p>
          <button
            onClick={() => (napArmed ? napMutation.mutate() : setNapArmed(true))}
            disabled={napMutation.isPending}
            className={`w-full py-2.5 rounded-xl text-sm font-medium border transition-colors cursor-pointer ${
              napArmed
                ? "bg-amber-500/15 border-amber-500/60 text-amber-400"
                : "bg-zinc-950 border-zinc-800 text-zinc-300 hover:text-zinc-100 hover:border-zinc-700"
            }`}
          >
            {napArmed ? "Tap again to put Kubi to sleep" : "Put Kubi to sleep"}
          </button>
        </div>
      ),
    },
    // SCREEN SLEEP ITEM
    {
      headerContent: (
        <div className="flex items-center gap-3 font-medium text-zinc-100">
          <Moon size={18} className="text-amber-500" /> Screen Sleep
        </div>
      ),
      bodyContent: (
        <div className="space-y-4 text-sm">
          <p className="text-xs text-zinc-500 leading-relaxed">
            The Mascot face turns its screen off after this much stillness. Tap or move Kubi to wake it.
            The Clock and Pomodoro faces stay on.
          </p>
          <div className="grid grid-cols-4 gap-2">
            {SLEEP_OPTIONS.map((opt) => {
              const isActive = (data.sleepTimeoutMin ?? 5) === opt.min;
              return (
                <button
                  key={opt.min}
                  onClick={() => mutation.mutate({ sleepTimeoutMin: opt.min })}
                  className={`py-2 rounded-xl text-xs font-medium border transition-colors cursor-pointer ${
                    isActive
                      ? "bg-amber-500/10 border-amber-500/50 text-amber-500"
                      : "bg-zinc-950 border-zinc-800 text-zinc-400 hover:text-zinc-200 hover:border-zinc-700"
                  }`}
                >
                  {opt.label}
                </button>
              );
            })}
          </div>
          {data.isSleeping && (
            <p className="text-xs text-zinc-500">Kubi's screen is asleep right now.</p>
          )}
        </div>
      ),
    },
    // NIGHT MODE ITEM
    {
      headerContent: (
        <div className="flex items-center gap-3 font-medium text-zinc-100">
          <MoonStar size={18} className="text-amber-500" /> Night Mode
          {data.isNight && (
            <span className="text-[10px] font-mono uppercase tracking-wider text-amber-500/80 bg-amber-500/10 px-2 py-0.5 rounded-md">
              {data.nightPreview ? "preview" : "on now"}
            </span>
          )}
        </div>
      ),
      bodyContent: (
        <div className="space-y-5 text-sm">
          <p className="text-xs text-zinc-500 leading-relaxed">
            During these hours only the faces you pick stay on, with the screen turned right down (the clock goes
            red). Any other face goes dark; tap Kubi to peek at it for 10 seconds. Battery reminders stay quiet in
            these hours too.
          </p>

          <div className="flex justify-between items-center">
            <span className="text-zinc-300 font-medium text-xs">Night mode</span>
            <button
              onClick={() => mutation.mutate({ nightOn: !nightOn })}
              aria-label={nightOn ? "Turn night mode off" : "Turn night mode on"}
              className={`shrink-0 px-2.5 py-1 rounded-md text-xs font-mono cursor-pointer ${
                nightOn ? "bg-amber-500/10 text-amber-500" : "bg-zinc-800 text-zinc-500"
              }`}
            >
              {nightOn ? "On" : "Off"}
            </button>
          </div>

          <div className={`grid grid-cols-2 gap-3 ${nightOn ? "" : "opacity-60"}`}>
            {(
              [
                { key: "nightFrom", label: "From", value: data.nightFrom ?? 23 * 60 },
                { key: "nightTo", label: "Until", value: data.nightTo ?? 6 * 60 + 30 },
              ] as const
            ).map((t) => (
              <label key={t.key} className="space-y-1.5 block">
                <span className="text-xs text-zinc-400">{t.label}</span>
                <input
                  type="time"
                  value={minutesToTime(t.value)}
                  onChange={(e) => {
                    const m = timeToMinutes(e.target.value);
                    if (m !== null && m !== t.value) mutation.mutate({ [t.key]: m });
                  }}
                  className="w-full bg-zinc-950 border border-zinc-800 rounded-xl px-3 py-2 font-mono text-zinc-200 [color-scheme:dark]"
                />
              </label>
            ))}
          </div>

          <div className="space-y-2">
            <span className="text-xs text-zinc-400 block">Faces that stay on at night</span>
            <div className="grid grid-cols-3 sm:grid-cols-5 gap-2">
              {NIGHT_FACE_OPTIONS.map((f) => {
                const on = (nightFaceMask & (1 << f.bit)) !== 0;
                const Icon = f.icon;
                return (
                  <button
                    key={f.bit}
                    onClick={() => mutation.mutate({ nightFaces: nightFaceMask ^ (1 << f.bit) })}
                    aria-pressed={on}
                    className={`flex flex-col items-center gap-1 py-2.5 rounded-xl text-[11px] font-medium border transition-colors cursor-pointer ${
                      on
                        ? "bg-amber-500/10 border-amber-500/50 text-amber-500"
                        : "bg-zinc-950 border-zinc-800 text-zinc-500 hover:text-zinc-300 hover:border-zinc-700"
                    }`}
                  >
                    <Icon size={16} />
                    {f.label}
                  </button>
                );
              })}
            </div>
          </div>

          <div className="space-y-1.5">
            <div className="flex justify-between text-xs">
              <span className="text-zinc-300 font-medium">Night brightness</span>
              <span className="font-mono text-amber-500">
                {nightLevelSlider.value} / {data.nightLevels ?? 10}
              </span>
            </div>
            <input
              type="range"
              min={1}
              max={data.nightLevels ?? 10}
              step={1}
              aria-label="Night brightness"
              {...nightLevelSlider.input}
              className="kubi-range"
            />
            <p className="text-[11px] text-zinc-500">1 is the faintest glow. Kubi shows a new level for 30 seconds.</p>
          </div>

          <button
            onClick={() => mutation.mutate({ nightPreview: !data.nightPreview })}
            className="w-full py-2.5 rounded-xl text-xs font-medium bg-zinc-950 hover:bg-zinc-900 text-zinc-300 border border-zinc-800 hover:border-zinc-700 transition-colors cursor-pointer"
          >
            {data.nightPreview ? "Stop the preview" : "Preview night for 30 seconds"}
          </button>
        </div>
      ),
    },
    // MAZE ITEM
    {
      headerContent: (
        <div className="flex items-center gap-3 font-medium text-zinc-100">
          <Gamepad2 size={18} className="text-amber-500" /> Maze
        </div>
      ),
      bodyContent: (
        <div className="space-y-4 text-sm">
          <p className="text-xs text-zinc-500 leading-relaxed">
            Lay Kubi on his back, screen to the sky, and tilt him to roll the ball to the checkered square. Each finished
            board unlocks the next, and every hundred boards the maze changes its colours.
          </p>
          <div className="grid grid-cols-2 gap-3">
            <div className="bg-zinc-950 p-3 rounded-xl border border-zinc-800/50">
              <span className="text-zinc-500 text-xs block mb-1">BOARD</span>
              <span className="font-mono text-zinc-200">
                {data.mazeBoard ?? 1} <span className="text-zinc-500">of {data.mazeCount ?? "-"}</span>
              </span>
            </div>
            <div className="bg-zinc-950 p-3 rounded-xl border border-zinc-800/50">
              <span className="text-zinc-500 text-xs block mb-1">BEST TIMES</span>
              <span className="font-mono text-zinc-200">{data.mazeSolved ?? 0}</span>
            </div>
          </div>

          <div className="bg-zinc-950 p-3 rounded-xl border border-zinc-800/50 space-y-3">
            <div className="flex justify-between items-baseline">
              <span className="text-zinc-500 text-xs">TROPHIES</span>
              <span className="text-xs text-zinc-500">
                {nextTrophy
                  ? `${nextTrophy.boards - mazeTop} more for ${nextTrophy.name}`
                  : "You beat Kubi. All of him."}
              </span>
            </div>
            <div className="grid grid-cols-3 gap-2">
              {TROPHIES.map((t) => {
                const won = mazeTop >= t.boards;
                return (
                  <div
                    key={t.boards}
                    className={`p-2 rounded-xl border text-center ${won ? "border-zinc-700 bg-zinc-900" : "border-zinc-800/50"}`}
                  >
                    <Trophy
                      size={20}
                      className="mx-auto mb-1"
                      style={{ color: won ? t.color : "#3f3f46" }}
                      aria-hidden
                    />
                    <p className={`text-[11px] leading-tight ${won ? "text-zinc-200" : "text-zinc-500"}`}>{t.name}</p>
                    <p className="text-[10px] text-zinc-500 mt-0.5">
                      {won ? "Won" : `${t.boards.toLocaleString("en")} boards`}
                    </p>
                  </div>
                );
              })}
            </div>
            {data.goldUnlocked && (
              <button
                onClick={() => mutation.mutate({ goldSkin: !data.goldSkin })}
                aria-pressed={!!data.goldSkin}
                className="w-full py-2.5 rounded-xl text-xs font-semibold bg-amber-500/15 hover:bg-amber-500/25 text-amber-400 border border-amber-500/40 transition-colors cursor-pointer"
              >
                {data.goldSkin ? "Gold skin is on. Switch it off" : "Put the gold skin on"}
              </button>
            )}
          </div>
          {!mazeResetArmed ? (
            <button
              onClick={() => setMazeResetArmed(true)}
              className="w-full py-2.5 rounded-xl text-xs font-medium bg-zinc-950 hover:bg-zinc-900 text-zinc-300 border border-zinc-800 hover:border-zinc-700 transition-colors cursor-pointer"
            >
              Reset maze progress...
            </button>
          ) : (
            <div className="space-y-3 p-4 rounded-2xl bg-amber-500/5 border border-amber-500/30">
              <p className="text-xs text-amber-100/80 leading-relaxed">
                Back to board 1, and every best time is forgotten. Your trophies and settings stay as they are.
              </p>
              <div className="grid grid-cols-2 gap-2">
                <button
                  onClick={() => setMazeResetArmed(false)}
                  className="py-2.5 rounded-xl text-xs font-medium bg-zinc-900 hover:bg-zinc-800 text-zinc-300 border border-zinc-700 transition-colors cursor-pointer"
                >
                  Cancel
                </button>
                <button
                  onClick={() => mazeResetMutation.mutate()}
                  disabled={mazeResetMutation.isPending}
                  className="py-2.5 rounded-xl text-xs font-semibold bg-amber-500/15 hover:bg-amber-500/25 text-amber-400 border border-amber-500/40 transition-colors cursor-pointer disabled:opacity-50"
                >
                  {mazeResetMutation.isPending ? "Resetting..." : "Reset the maze"}
                </button>
              </div>
            </div>
          )}
        </div>
      ),
    },
    // SOUND ITEM
    {
      headerContent: (
        <div className="flex items-center gap-3 font-medium text-zinc-100">
          <Volume2 size={18} className="text-amber-500" /> Sound
        </div>
      ),
      bodyContent: (
        <div className="space-y-4 text-sm">
          <p className="text-xs text-zinc-500 leading-relaxed">
            Volume of Kubi's chimes. Kubi plays a short chime at the new level when you let go.
          </p>
          <div className="flex items-center gap-3">
            {volume === 0 ? (
              <VolumeX size={16} className="text-zinc-500 shrink-0" />
            ) : (
              <Volume2 size={16} className="text-amber-500 shrink-0" />
            )}
            <input
              type="range"
              min={0}
              max={100}
              step={5}
              aria-label="Chime volume"
              {...volumeSlider.input}
              className="kubi-range flex-1"
            />
            <span className="font-mono text-xs text-zinc-300 w-10 text-right">
              {volume === 0 ? "Off" : `${volume}%`}
            </span>
          </div>
        </div>
      ),
    },
    // HARDWARE & TELEMETRY ITEM
    {
      headerContent: (
        <div className="flex items-center gap-3 font-medium text-zinc-100">
          <Activity size={18} className="text-amber-500" /> Hardware & Telemetry
        </div>
      ),
      bodyContent: (
        <div className="space-y-4">
          <div className="flex justify-between items-center mb-2">
            <p className="text-xs text-zinc-500">Live telemetry from Core 0 / Core 1</p>
            <button
              onClick={() => qc.invalidateQueries({ queryKey: ["kubiState"] })}
              className="flex items-center gap-1.5 px-2.5 py-1 bg-zinc-800 hover:bg-zinc-700 text-zinc-300 text-xs rounded-lg transition-colors cursor-pointer"
            >
              <RefreshCw size={12} />
              Resync
            </button>
          </div>
          <div className="grid grid-cols-2 gap-3 text-sm">
            <div className="bg-zinc-950 p-3 rounded-xl border border-zinc-800/50">
              <span className="text-zinc-500 text-xs block mb-1 flex items-center gap-1">
                <Thermometer size={12} className="text-amber-500" /> ROOM TEMP
              </span>
              <span className="font-mono text-amber-500">{data.temp.toFixed(1)} °C</span>
            </div>
            <div className="bg-zinc-950 p-3 rounded-xl border border-zinc-800/50">
              <span className="text-zinc-500 text-xs block mb-1 flex items-center gap-1">
                {data.batteryState === "charging" ? (
                  <BatteryCharging size={12} className="text-amber-500" />
                ) : data.batteryState === "full" ? (
                  <BatteryFull size={12} className="text-amber-500" />
                ) : (
                  <Battery size={12} className="text-amber-500" />
                )}{" "}
                BATTERY
              </span>
              <span className="font-mono text-zinc-300">
                {data.batteryState === "disconnected" ? "No battery" : data.battery < 0 ? "--%" : `${data.battery}%`}
                {data.batteryVoltage && data.batteryState !== "disconnected" ? (
                  <span className="text-zinc-500"> · {data.batteryVoltage.toFixed(2)} V</span>
                ) : null}
              </span>
              <span className="block text-[11px] text-zinc-500 mt-0.5">{batteryLine(data)}</span>
            </div>
            <div className="bg-zinc-950 p-3 rounded-xl border border-zinc-800/50">
              <span className="text-zinc-500 text-xs block mb-1 flex items-center gap-1">
                <Gauge size={12} className="text-amber-500" /> AIR PRESSURE
              </span>
              <span className="font-mono text-zinc-300">{data.pressure ? `${data.pressure.toFixed(1)} hPa` : "-"}</span>
            </div>
            <div className="bg-zinc-950 p-3 rounded-xl border border-zinc-800/50">
              <span className="text-zinc-500 text-xs block mb-1 flex items-center gap-1">
                <Wifi size={12} className="text-amber-500" /> NETWORK
              </span>
              <span className="font-mono text-zinc-300">kubi.local</span>
            </div>
            <div className="bg-zinc-950 p-3 rounded-xl border border-zinc-800/50">
              <span className="text-zinc-500 text-xs block mb-1 flex items-center gap-1">
                <BellRing size={12} className="text-amber-500" /> ALERTS API
              </span>
              <span className="font-mono text-zinc-300">/api/override</span>
            </div>
          </div>
        </div>
      ),
    },
    // FACTORY RESET ITEM
    {
      headerContent: (
        <div className="flex items-center gap-3 font-medium text-zinc-100">
          <TriangleAlert size={18} className="text-rose-400" /> Factory Reset
        </div>
      ),
      bodyContent: (
        <div className="space-y-4 text-sm">
          <p className="text-xs text-zinc-500 leading-relaxed">
            Erases every saved WiFi network and all settings (Pomodoro, clock style, screen sleep), then
            restarts Kubi into setup mode as if it were new.
          </p>
          {!resetArmed ? (
            <button
              onClick={() => setResetArmed(true)}
              className="w-full py-2.5 rounded-xl text-xs font-medium bg-zinc-950 hover:bg-rose-500/10 text-rose-400 border border-zinc-800 hover:border-rose-500/40 transition-colors cursor-pointer"
            >
              Factory reset...
            </button>
          ) : (
            <div className="space-y-3 p-4 rounded-2xl bg-rose-500/5 border border-rose-500/30">
              <p className="text-xs text-rose-200 leading-relaxed">
                This can't be undone. Kubi will disconnect from this WiFi. To use it again, join the{" "}
                <span className="font-mono">Kubi-Setup</span> network and pick a WiFi.
              </p>
              <div className="grid grid-cols-2 gap-2">
                <button
                  onClick={() => setResetArmed(false)}
                  className="py-2.5 rounded-xl text-xs font-medium bg-zinc-900 hover:bg-zinc-800 text-zinc-300 border border-zinc-700 transition-colors cursor-pointer"
                >
                  Cancel
                </button>
                <button
                  onClick={() => factoryResetMutation.mutate()}
                  disabled={factoryResetMutation.isPending}
                  className="py-2.5 rounded-xl text-xs font-semibold bg-rose-500/20 hover:bg-rose-500/30 text-rose-300 border border-rose-500/50 transition-colors cursor-pointer disabled:opacity-50"
                >
                  {factoryResetMutation.isPending ? "Erasing..." : "Erase everything"}
                </button>
              </div>
            </div>
          )}
        </div>
      ),
    },
  ];

  if (isLoading) {
    return (
      <div className="min-h-screen bg-zinc-950 text-amber-500 flex items-center justify-center tracking-widest uppercase text-sm">
        Connecting to Kubi...
      </div>
    );
  }

  if (liveData === undefined) {
    // Never reached the cube: show that plainly rather than fake values
    return (
      <div className="min-h-screen bg-zinc-950 text-zinc-100 flex items-center justify-center p-6 font-montserrat">
        <div className="max-w-sm text-center space-y-4">
          <WifiOff size={32} className="mx-auto text-amber-500" />
          <h1 className="text-lg font-medium">Can't reach Kubi</h1>
          <p className="text-sm text-zinc-500 leading-relaxed">
            Make sure Kubi is switched on and this device is on the same WiFi network, then open{" "}
            <span className="font-mono text-zinc-300">http://kubi.local</span>.
          </p>
          <button
            onClick={() => refetch()}
            className="px-4 py-2 bg-zinc-800 hover:bg-zinc-700 text-amber-500 border border-amber-500/30 rounded-xl text-xs font-medium transition-colors cursor-pointer"
          >
            Try again
          </button>
        </div>
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-zinc-950 text-zinc-100 p-6 pb-24 font-montserrat">
      {isStale && (
        <div className="sticky top-0 z-10 -mx-6 -mt-6 mb-6 px-6 py-3 bg-rose-500/10 border-b border-rose-500/30 text-rose-300 text-xs flex items-center justify-center gap-2">
          <WifiOff size={14} />
          Lost connection to Kubi. Showing the last state from{" "}
          {new Date(dataUpdatedAt).toLocaleTimeString()}.
        </div>
      )}
      <div
        className={`max-w-md mx-auto space-y-6 transition-opacity ${
          isStale ? "opacity-50 pointer-events-none select-none" : ""
        }`}
        aria-disabled={isStale}
      >
        {/* 3D WIREFRAME SPINNING CUBE */}
        <SpinningCube />

        {/* HEADER */}
        <header className="space-y-1 mb-6 mt-4 text-center">
          <h1 onClick={onTitleTap} className="text-4xl font-medium tracking-[0.3em] text-center select-none">
            KUBI
          </h1>
          <p className="text-zinc-500 text-sm tracking-wide text-center">
            Desk Companion
          </p>
        </header>

        {creatorOpen && (
          <div className="mb-6">
            <CreatorPanel
              mascotScene={data.mascotScene}
              mascotPreview={data.mascotPreview}
              mascotPreviewLeftMin={data.mascotPreviewLeftMin}
              onClose={() => setCreator(false)}
            />
          </div>
        )}

        {/* ================================================================= */}
        {/* DYNAMIC CONTEXTUAL SECTION (RESPONDS TO ACTIVE STATE OF CUBE)   */}
        {/* ================================================================= */}
        {data.mode === 1 ? (
          // --- POMODORO CONTEXTUAL HERO ---
          <section className="bg-zinc-900 border border-zinc-800 rounded-3xl p-6 shadow-2xl relative overflow-hidden transition-all">
            {/* Ambient Background Glow matching active phase color */}
            <div
              className="absolute -top-12 -right-12 w-40 h-40 rounded-full blur-3xl opacity-25 pointer-events-none transition-all duration-500"
              style={{ backgroundColor: activePhaseColor }}
            />

            <div className="flex justify-between items-center mb-2">
              <div className="flex items-center gap-2">
                <span
                  className="w-2.5 h-2.5 rounded-full animate-pulse"
                  style={{ backgroundColor: activePhaseColor }}
                />
                <span
                  className="text-xs font-bold tracking-widest uppercase"
                  style={{ color: activePhaseColor }}
                >
                  {pomo.phaseName}
                </span>
              </div>
              <span className="text-xs font-medium text-zinc-400 bg-zinc-950 px-2.5 py-1 rounded-full border border-zinc-800">
                Session {pomo.cycle + 1} of {pomo.cycleTarget}
              </span>
            </div>

            {/* Countdown */}
            <div className="text-center py-4">
              <div
                className="text-6xl font-light tabular-nums tracking-tight font-mono transition-colors"
                style={{ color: activePhaseColor }}
              >
                {formatTime(pomo.remaining)}
              </div>
              <p className="text-xs text-zinc-500 mt-2 font-medium tracking-wide">
                {!pomo.isStarted
                  ? "READY (TAP CUBE TO START)"
                  : pomo.isPaused
                  ? "PAUSED (TAP CUBE TO RESUME)"
                  : "TICKING ON KUBI SCREEN"}
              </p>
            </div>

            {/* Progress Bar */}
            <div className="w-full bg-zinc-950 h-2 rounded-full overflow-hidden mb-6 border border-zinc-800">
              <div
                className="h-full rounded-full transition-all duration-300"
                style={{
                  width: `${Math.min(100, Math.max(0, ((pomo.total - pomo.remaining) / (pomo.total || 1)) * 100))}%`,
                  backgroundColor: activePhaseColor,
                }}
              />
            </div>

            {/* Action Buttons: Play/Pause, Skip, Reset */}
            <div className="grid grid-cols-3 gap-2.5">
              <button
                onClick={() => {
                  if (!pomo.isStarted) {
                    pomodoroActionMutation.mutate("play");
                  } else {
                    pomodoroActionMutation.mutate(pomo.isPaused ? "play" : "pause");
                  }
                }}
                className="py-2.5 flex items-center justify-center gap-1.5 rounded-xl text-xs font-medium bg-zinc-950 hover:bg-zinc-800 text-zinc-200 transition-colors cursor-pointer border border-zinc-800"
              >
                {!pomo.isStarted ? (
                  <>
                    <Play size={14} className="fill-current text-amber-500" />
                    Start
                  </>
                ) : pomo.isPaused ? (
                  <>
                    <Play size={14} className="fill-current text-amber-500" />
                    Resume
                  </>
                ) : (
                  <>
                    <Pause size={14} className="text-amber-500" />
                    Pause
                  </>
                )}
              </button>
              <button
                onClick={() => pomodoroActionMutation.mutate("skip")}
                className="py-2.5 flex items-center justify-center gap-1.5 rounded-xl text-xs font-medium bg-zinc-950 hover:bg-zinc-800 text-zinc-200 transition-colors cursor-pointer border border-zinc-800"
              >
                <SkipForward size={14} className="text-sky-400" />
                Skip
              </button>
              <button
                onClick={() => pomodoroActionMutation.mutate("reset")}
                className="py-2.5 flex items-center justify-center gap-1.5 rounded-xl text-xs font-medium bg-zinc-950 hover:bg-zinc-800 text-zinc-200 transition-colors cursor-pointer border border-zinc-800"
              >
                <RotateCcw size={14} className="text-zinc-400" />
                Reset
              </button>
            </div>
          </section>
        ) : (
          // --- NON-POMODORO CONTEXTUAL CARD ---
          // Icon in its own column; label, name, hint and the face's one action
          // each get a full line, so nothing squeezes on a phone.
          <section className="bg-zinc-900 border border-zinc-800 rounded-3xl p-5 shadow-xl flex items-start gap-4">
            <div className="shrink-0 p-3 bg-amber-500/10 border border-amber-500/30 rounded-2xl text-amber-500">
              <activeFace.icon size={22} />
            </div>
            <div className="min-w-0 flex-1 space-y-1">
              <p className="text-[11px] font-semibold uppercase tracking-wider text-zinc-500">
                Current face{" · "}
                {activeFace.name.includes(":") ? activeFace.name.split(":")[0] : ""}
              </p>
              <h2 className="text-base font-medium text-zinc-100 leading-snug">
                {activeFace.name.includes(":") ? activeFace.name.split(":")[1].trim() : activeFace.name}
              </h2>
              <p className="text-xs text-zinc-500 leading-relaxed">
                {data.mode === 0
                  ? "Shake Kubi to switch between the digital and analog clock."
                  : data.mode === 2
                  ? data.mascotPreview
                    ? "Showing a scene you picked. Tap Kubi and he blinks."
                    : "Kubi picks his scene from the time and day. Tap him and he blinks."
                  : data.mode === 3
                  ? "Tap Kubi for the next colour."
                  : data.mode === MAZE_MODE.id
                  ? "Tilt to roll the ball to the checkered square. Stand him up and hold 2 s to leave."
                  : activeFace.desc}
              </p>
              {data.mode === 0 && (
                <button
                  onClick={() => mutation.mutate({ clockAnalog: !data.clockAnalog })}
                  className="mt-2 px-3 py-1.5 bg-zinc-800 hover:bg-zinc-700 text-amber-500 border border-amber-500/30 rounded-xl text-xs font-medium transition-colors cursor-pointer"
                >
                  {data.clockAnalog ? "Show digital clock" : "Show analog clock"}
                </button>
              )}
              {data.mode === 2 && data.mascotPreview && (
                <button
                  onClick={() => mutation.mutate({ mascotScene: -1 })}
                  className="mt-2 px-3 py-1.5 bg-zinc-800 hover:bg-zinc-700 text-zinc-300 border border-zinc-700 rounded-xl text-xs font-medium transition-colors cursor-pointer"
                >
                  Let Kubi choose
                </button>
              )}
            </div>
          </section>
        )}

        {/* 1. OPERATING MODE SELECTOR (MANUAL OVERRIDE) */}
        <section className="bg-zinc-900 border border-zinc-800 rounded-3xl p-6 shadow-xl space-y-4">
          <div className="flex justify-between items-center">
            <div>
              <p className="text-zinc-500 text-xs font-semibold tracking-wider mb-1">
                ORIENTATION FACES
              </p>
              <h2 className="text-lg font-medium text-zinc-200">
                Cube Modes
              </h2>
            </div>
            <span className="px-2.5 py-1 text-xs font-medium rounded-full bg-amber-500/10 text-amber-500 border border-amber-500/30">
              {data.mode === MAZE_MODE.id ? "Screen up" : `Face ${data.mode + 1}`}
            </span>
          </div>

          <div className="grid grid-cols-2 gap-2.5 pt-2">
            {FACE_MODES.map((mode) => {
              const Icon = mode.icon;
              const isActive = data.mode === mode.id;
              return (
                <button
                  key={mode.id}
                  onClick={() => mutation.mutate({ mode: mode.id })}
                  className={`p-3 text-left rounded-2xl transition-all border cursor-pointer ${
                    isActive
                      ? "bg-amber-500/10 border-amber-500/50 text-amber-500 shadow-[0_0_15px_rgba(245,158,11,0.15)]"
                      : "bg-zinc-950/60 border-zinc-800 text-zinc-400 hover:text-zinc-200 hover:border-zinc-700"
                  }`}
                >
                  <div className="flex items-center gap-2 mb-1">
                    <Icon size={16} />
                    <span className="text-xs font-semibold">{mode.name.split(":")[1] || mode.name}</span>
                  </div>
                  <p className="text-[11px] text-zinc-500 leading-tight line-clamp-1">{mode.desc}</p>
                </button>
              );
            })}
          </div>

          <p className="flex items-center gap-2 pt-2 border-t border-zinc-800/80 text-xs text-zinc-500">
            <Gamepad2 size={14} className="text-zinc-400" />
            Lay Kubi on his back, screen to the sky, for the tilt maze.
          </p>
        </section>

        {/* 2. ACCORDION (POMODORO, SLEEP, HARDWARE TELEMETRY) */}
        <div className="pt-2">
          <Accordion items={accordionItems} />
        </div>

        {/* 3. MANUAL & SIMULATOR LINKS */}
        <div className="pt-12 flex items-center justify-center gap-6">
          {__KUBI_SIM__ && (
            <>
              <Link to="/sim" className="text-amber-500 hover:text-amber-400 text-xs font-semibold tracking-widest uppercase transition-colors flex items-center gap-1.5">
                <span className="w-2 h-2 rounded-full bg-amber-500 animate-pulse" />
                Launch Virtual Hardware Workbench
              </Link>
              <span className="text-zinc-700">•</span>
            </>
          )}
          <Link to="/manual" className="text-zinc-400 hover:text-amber-500 text-xs underline tracking-widest uppercase transition-colors">
            Kubi User Manual &amp; Gestures Guide
          </Link>
        </div>
      </div>
    </div>
  );
}

export default function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <KubiDashboard />
      <Toaster position="bottom-center" richColors closeButton />
    </QueryClientProvider>
  );
}
