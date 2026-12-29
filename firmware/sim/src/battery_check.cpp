// Flat-battery check: does Kubi come back from flat cells, and only when he
// should? Runs the real BatteryMonitor, BatterySleepGuard and BatteryStartup
// (Battery.h), the same decisions main.cpp follows.
//
//   powershell -ExecutionPolicy Bypass -File firmware/sim/battery_check.ps1
//
// The model is simple on purpose: a 5.2 Ah pack (open-circuit curve plus
// 0.1 ohm), a TP4056 (0.13 A below 2.9 V, else its full current up to 4.2 V)
// and the protection (cuts at 2.5 V; only the charger brings the cells back).
// The figures are datasheet or bench values, not a recording of the cube: it
// tests the decisions, it does not predict minutes.
//
// Not covered: the hardware part left in main.cpp (which reset or wake it was,
// the pins, the screen, NVS and deep sleep itself).
#include "Battery.h"
#include <stdio.h>
#include <initializer_list>

struct Cube {
    // Pack
    double ah;                 // charge left, 0..5.2
    double chargerA;           // 0 = unplugged
    bool guarded;              // false = the firmware before 2026-12-29
    bool useMark = true;       // false = as if the start mark were never stored
    double blindS = 0;         // how long the charger's 4.2 V hides the cells
    // Kubi
    enum { OFF, ASLEEP, RUNNING } mode = OFF;
    bool cut = false;
    BatteryMonitor mon;
    BatterySleepGuard guard = {}; // RTC memory
    bool forced = false, marked = false; // BatteryStartup, kept for the whole start
    bool nvsMark = false;
    double t = 0, nextCheck = 0, nextRead = 0, startedAt = -1, blindUntil = 0;
    int starts = 0, deaths = 0;
    double volts = 0;

    static double ocv(double ah) {
        static const double A[] = { 0,    0.02, 0.06, 0.12, 0.20, 0.35, 0.60, 1.3,  2.6,  3.9,  4.7,  5.2 };
        static const double V[] = { 2.40, 2.70, 2.95, 3.15, 3.30, 3.45, 3.61, 3.72, 3.82, 3.98, 4.10, 4.20 };
        if (ah <= 0) return V[0];
        for (int i = 1; i < 12; i++)
            if (ah < A[i]) return V[i - 1] + (V[i] - V[i - 1]) * (ah - A[i - 1]) / (A[i] - A[i - 1]);
        return V[11];
    }

    // A fresh BatteryStartup per boot, as on the cube
    void start(const BatteryStartup& b) {
        forced = b.forced;
        marked = b.marked;
        mode = RUNNING; starts++; startedAt = t; mon = BatteryMonitor(); nextRead = t + 10;
    }
    void sleep() { mode = ASLEEP; nextCheck = t + 60; }
    double reading() const { return t < blindUntil ? 4.2 : volts; }
    void pickUpFromNap() {
        BatteryStartup b(guard);
        if (b.napPickup((float)reading())) start(b);
        else sleep();
    }

    void step(double dt) {
        t += dt;
        if (cut && chargerA > 0) { cut = false; blindUntil = t + blindS; }
        double load = mode == RUNNING ? 0.30 : mode == ASLEEP ? 0.02 : 0.0;
        double rest = ocv(ah);
        double in = chargerA <= 0 ? 0 : rest < 2.9 ? 0.13 : chargerA;
        if (chargerA > 0 && rest + in * 0.1 > 4.2) in = (4.2 - rest) / 0.1;
        double net = cut ? 0 : in - load;
        ah += net * dt / 3600.0;
        if (ah > 5.2) ah = 5.2;
        if (ah < 0) ah = 0;
        volts = ocv(ah) + net * 0.1;

        if (!cut && volts <= 2.5 && net < 0) { // the protection lets go
            cut = true;
            if (mode != OFF) { mode = OFF; deaths++; guard = {}; }
            return;
        }
        if (cut) return;
        if (mode == OFF) {         // power just came (back) on
            BatteryStartup b(guard);
            bool mark = useMark && nvsMark;
            bool go = b.powerOn((float)reading(), mark);
            if (guarded) nvsMark = mark;
            if (go || !guarded) start(b);
            else sleep();
        } else if (mode == ASLEEP && t >= nextCheck) {
            nextCheck = t + 60;
            BatteryStartup b(guard);
            if (b.timerWake((float)reading())) start(b);
        } else if (mode == RUNNING && t >= nextRead) {
            nextRead = t + 2;
            mon.update((float)reading(), (uint32_t)(t * 1000));
            BatteryStartup b(guard);
            b.forced = forced;
            b.marked = marked;
            bool down = guarded ? b.mustSleep(mon) : mon.empty();
            if (b.takeMark((uint32_t)((t - startedAt) * 1000), down)) nvsMark = false;
            marked = b.marked;
            if (down) { b.beginSleep(mon); sleep(); }
        }
    }
    void run(double seconds) { for (double e = t + seconds; t < e;) step(0.5); }
};

static int failures = 0;
static void check(bool ok, const char* what) {
    printf("  %s %s\n", ok ? "PASS" : "FAIL", what);
    if (!ok) failures++;
}
static Cube cube(double ah, double chargerA, bool guarded) {
    Cube c;
    c.ah = ah;
    c.chargerA = chargerA;
    c.guarded = guarded;
    return c;
}

int main() {
    for (double amps : { 0.5, 1.0 }) {
        printf("Protection tripped, then plugged in (%.1f A charger)\n", amps);
        Cube before = cube(0.01, amps, false), after = cube(0.01, amps, true);
        before.cut = after.cut = true;
        before.run(6 * 3600);
        after.run(6 * 3600);
        printf("  old: %d starts, %d deaths, %.2f V after 6 h\n", before.starts, before.deaths, before.volts);
        printf("  new: %d starts, %d deaths, %.2f V after 6 h, up after %.0f min\n",
               after.starts, after.deaths, after.volts, after.startedAt / 60);
        check(after.starts == 1 && after.deaths == 0 && after.mode == Cube::RUNNING, "starts once and stays up");
    }

    printf("Runs flat on battery, then plugged in after a while asleep\n");
    {
        Cube c = cube(0.5, 0, true);
        c.run(3 * 3600);
        check(c.mode == Cube::ASLEEP, "went to sleep when empty");
        c.run(1800);
        check(c.mode == Cube::ASLEEP && c.starts == 1, "does not wake without the charger");
        c.chargerA = 0.5;
        c.run(3 * 3600);
        printf("  back up at %.2f h, %.2f V\n", c.startedAt / 3600, c.volts);
        check(c.mode == Cube::RUNNING && c.starts == 2 && c.deaths == 0, "wakes on a weak 0.5 A port and stays up");
    }

    printf("Healthy cells\n");
    {
        Cube c = cube(3.0, 0, true);
        c.run(3600);
        check(c.starts == 1 && c.startedAt <= 1 && c.mode == Cube::RUNNING, "starts at once, no waiting");
    }

    printf("Flat cells look full: the charger's 4.2 V hides them as power returns\n");
    {
        // Too little charge to last until critical() notices: the start dies
        Cube c = cube(0.0005, 0.5, true);
        c.cut = true;
        c.blindS = 3;
        Cube noMark = c;
        noMark.useMark = false;
        c.run(6 * 3600);
        noMark.run(1800);
        printf("  with the mark: %d starts, %d deaths; without: %d deaths in 30 min\n", c.starts, c.deaths, noMark.deaths);
        check(c.deaths == 1 && c.starts == 2 && c.mode == Cube::RUNNING, "one failed start, then charges first and stays up");
        check(noMark.deaths > 5, "without the mark he would keep failing (so this tests the mark)");
        check(!c.nvsMark, "the mark is gone once a start has held");
    }
    {
        Cube c = cube(0.02, 0.5, true);
        c.cut = true;
        c.blindS = 3;
        c.run(300);
        check(c.starts == 1 && c.deaths == 0 && c.mode == Cube::ASLEEP, "with a little left he notices and sleeps before dying");
        check(!c.nvsMark, "and a planned sleep leaves no mark");
    }

    printf("Start mark on its own\n");
    {
        BatterySleepGuard g = {};
        auto powerOn = [&](float v, bool& mark) { return BatteryStartup(g).powerOn(v, mark); };
        bool m = false;
        check(powerOn(3.9f, m) && m, "a normal start is marked");
        m = true;
        check(powerOn(3.9f, m) && m, "after a failed start, healthy cells still start");
        m = true;
        check(!powerOn(3.6f, m) && !m && g.charging, "after a failed start, weak cells charge first");
        m = true;
        check(!powerOn(4.2f, m), "after a failed start, a suspicious 4.2 V charges first");
        m = true;
        check(powerOn(0.2f, m) && m, "no cells (ESP32's own USB): starts, mark untouched");
        BatteryStartup b(g);
        m = false;
        b.powerOn(3.9f, m);
        check(!b.takeMark(59000, false) && b.takeMark(61000, false) && !b.takeMark(62000, false), "cleared once, after a minute");
        g.begin(true);
        BatteryStartup f(g);
        for (int i = 0; i < 119; i++) f.timerWake(2.8f);
        BatteryMonitor low;
        for (int i = 1; i < 60; i++) low.update(2.8f, i * 2000);
        check(low.critical() && f.timerWake(2.8f) && f.forced && !f.mustSleep(low), "started after giving up waiting: stays up on low readings");
    }

    printf("Picked up from a nap\n");
    {
        Cube c = cube(0.12, 0, true);   // ~3.15 V
        c.volts = Cube::ocv(c.ah);
        c.pickUpFromNap();
        check(c.mode == Cube::ASLEEP && c.starts == 0, "flat: does not start");
        c.run(1800);
        check(c.mode == Cube::ASLEEP, "and stays asleep without the charger");
        c.chargerA = 0.5;
        c.run(3 * 3600);
        check(c.mode == Cube::RUNNING && c.starts == 1 && c.deaths == 0, "starts once charged");

        Cube slow = cube(0.12, 0.5, true); // napped flat with the charger already in
        slow.volts = Cube::ocv(slow.ah) + 0.05;
        slow.pickUpFromNap();
        slow.run(3 * 3600);
        check(slow.starts == 1 && slow.mode == Cube::RUNNING, "flat but already charging: notices the climb and starts");

        BatterySleepGuard g = {};
        check(BatteryStartup(g).napPickup(3.35f), "low but not flat: wakes normally");
        check(BatteryStartup(g).napPickup(0.2f), "no cells (ESP32's own USB): wakes normally");
    }

    printf("Guard on its own\n");
    {
        BatterySleepGuard g;
        g.begin(false);
        bool woke = false;
        for (int i = 0; i < 600; i++) woke |= g.readyToStart(3.36f + 0.09f * (1 - expf(-i / 30.0f)));
        check(!woke, "resting cells creeping up to 3.45 V do not wake him");
        g.begin(true);
        int n = 0;
        while (n < 1000 && !g.readyToStart(2.8f)) n++;
        check(n == 119, "a reading stuck low on the charger starts anyway after 2 h");
        g.begin(false);
        woke = false;
        for (int i = 0; i < 1000; i++) woke |= g.readyToStart(2.8f);
        check(!woke, "a flat cell without the charger never does");
        g.begin(false);
        check(g.readyToStart(0.2f), "no cells at all (ESP32's own USB): starts");
        g.begin(true);
        g.readyToStart(3.40f);
        g.readyToStart(3.30f);
        check(!g.charging, "unplugging is noticed");
    }

    printf(failures ? "\n%d check(s) FAILED\n" : "\nAll checks passed\n", failures);
    return failures ? 1 : 0;
}
